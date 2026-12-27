"""Authenticated WHEP signaling. Only the backend can select a source URL."""
import re
from urllib.parse import urlsplit

from flask import Response, jsonify, request
from flask_login import current_user, login_required
from itsdangerous import BadSignature, URLSafeSerializer

from engine.media import Relay
from engine.recorder import auto_detect_substream
from models import db, Camera


def source_for(camera, quality):
    if camera.stream_url.startswith('spc://'):
        from engine.spc import stream_urls
        main, sub = stream_urls(camera)
    else:
        main = camera.stream_url
        sub = camera.sub_stream_url or auto_detect_substream(main)
    if quality == 'sub' and sub and sub != main:
        return 'sub', sub
    return 'main', main


def install(app, engine):
    relay = engine.relay = Relay(app.instance_path)
    signer = URLSafeSerializer(app.secret_key, salt='viewer-whep')

    @app.post('/api/rtc/<int:camera_id>/<quality>')
    @login_required
    def rtc_offer(camera_id, quality):
        if not relay.host:
            return '', 503
        if quality not in ('main', 'sub') or request.mimetype != 'application/sdp':
            return '', 400
        if not request.content_length or request.content_length > 65536:
            return '', 413
        offer = request.get_data()
        if not offer.startswith(b'v=0') or b'm=video ' not in offer:
            return '', 400
        camera = db.session.get(Camera, camera_id)
        if camera is None:
            return '', 404
        if not current_user.can_access_camera(camera):
            return ('', 403)
        uid = current_user.get_id()
        try:
            profile, source = source_for(camera, quality)
            db.session.remove()
            name = relay.path(camera_id, profile, source)
            reply = relay.call('POST', f'{name}/whep', whep=True, data=offer,
                               headers={'Content-Type': 'application/sdp'}, timeout=12)
            if reply.status_code != 201 or not reply.content.startswith(b'v=0'):
                return '', 502
            location = urlsplit(reply.headers.get('Location', '')).path
            session = location.split('/')[-1]
            if not re.fullmatch(r'[a-zA-Z0-9_-]{8,128}', session):
                return '', 502
            token = signer.dumps([uid, name, session])
            return jsonify(answer=reply.text, session=token, profile=profile)
        except Exception as exc:
            # Source URLs may include passwords. Never log exception text.
            app.logger.warning('Camera %d WHEP failed (%s)', camera_id, type(exc).__name__)
            return '', 502

    @app.post('/api/rtc/close')
    @login_required
    def rtc_close():
        if not request.content_length or request.content_length > 1024:
            return '', 400
        try:
            uid, name, session = signer.loads(request.get_data(as_text=True))
        except (BadSignature, ValueError, TypeError):
            return '', 400
        if current_user.get_id() != uid:
            return '', 403
        try:
            relay.call('DELETE', f'{name}/whep/{session}', whep=True, timeout=1)
        except OSError:
            pass  # ICE timeout also closes abandoned sessions.
        return Response(status=204)

    return relay

"""SPC inventory and optional LAN streaming. Cloud registration never implies a live connection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Lock
import time
import hashlib
import ipaddress
import json
import os
import re
from pathlib import Path
from urllib.parse import quote, urlsplit

from cryptography.fernet import Fernet
from flask import current_app, flash, redirect, url_for
from sqlalchemy.exc import IntegrityError

from models import Camera, CameraGroup, SpcRecorder, SpcChannel, db


def vault():
    # Keep the encryption key outside the repository and outside the SQL database.
    path = Path(current_app.instance_path) / 'spc.key'
    if not path.exists():
        if SpcRecorder.query.first():
            raise RuntimeError('Restore instance/spc.key before using existing SPC devices')
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
                f.write(Fernet.generate_key())
        except FileExistsError:
            pass
    return Fernet(path.read_bytes())


@contextmanager
def onvif_device(ip, port, user, password):
    from onvif import ONVIFCamera
    from requests import Session
    from zeep.transports import Transport

    class RecorderSession(Session):
        def request(self, method, url, **kwargs):
            target = urlsplit(url)
            if target.hostname != ip or target.scheme not in ('http', 'https'):
                raise ValueError('Unexpected ONVIF service address')
            kwargs['allow_redirects'] = False
            return super().request(method, url, **kwargs)

    with RecorderSession() as session:
        session.trust_env = False
        transport = Transport(session=session, timeout=5, operation_timeout=5)
        device = ONVIFCamera(ip, port, user, password, transport=transport, no_cache=True)
        yield device


# Share one bounded, cached ONVIF check per recorder across open viewers.
_checks = {}
_specs = {}
_specs_lock = Lock()


def profile_specs():
    with _specs_lock:
        return {rid: _specs.get(tag, (0, []))[1] for rid, (tag, _, _) in _checks.copy().items()}


def _read_specs(device):
    sources = {}
    for p in device.create_media_service().GetProfiles():
        source = getattr(p.VideoSourceConfiguration, 'SourceToken', None)
        encoder = p.VideoEncoderConfiguration
        if not source or not encoder:
            continue
        size = encoder.Resolution
        fps = getattr(getattr(encoder, 'RateControl', None), 'FrameRateLimit', None)
        codec = str(getattr(encoder, 'Encoding', '') or '')[:20]
        label = f'{size.Width}x{size.Height} {codec}'
        if fps:
            label += f' {fps} fps'
        sources.setdefault(source, []).append((size.Width * size.Height, label))
    return [[text for _, text in sorted(items, reverse=True)] for items in sources.values()]
_lock = Lock()
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='spc-health')


def _check_device(credentials, key):
    try:
        data = json.loads(key.decrypt(credentials))
        if not data.get('onvif_port'):
            return 'unknown'
        with onvif_device(data['ip'], data['onvif_port'], data['user'], data['password']) as device:
            if not device.devicemgmt.GetDeviceInformation():
                return 'failed'
            tag = hashlib.sha256(credentials).digest()
            with _specs_lock:
                due = time.monotonic() >= _specs.get(tag, (0, []))[0]
            if due:
                try:
                    specs = _read_specs(device)
                except Exception:
                    specs = []
                with _specs_lock:
                    _specs[tag] = (time.monotonic() + (600 if specs else 45), specs)
            return 'connected'
    except Exception:
        return 'failed'


def connection_states():
    rows = (db.session.query(SpcRecorder.id, SpcRecorder.credentials)
            .filter(SpcRecorder.mode == 'onvif', SpcRecorder.channels.any()).all())
    states = {}
    if not rows:
        return states
    now = time.monotonic()
    try:
        key = vault()
    except (OSError, RuntimeError, ValueError):
        return {id: 'failed' for id, _ in rows}
    with _lock:
        for stale in _checks.keys() - {id for id, _ in rows}:
            del _checks[stale]
        for id, credentials in rows:
            tag = hashlib.sha256(credentials).digest()
            previous, started, task = _checks.get(id, (None, 0, None))
            if previous != tag or (task.done() and now - started >= 45):
                task = _pool.submit(_check_device, credentials, key)
                _checks[id] = (tag, now, task)
            states[id] = task.result() if task.done() else 'checking'
        with _specs_lock:
            for stale in _specs.keys() - {item[0] for item in _checks.values()}:
                del _specs[stale]
    return states


def get_profiles(ip, port, user, password, count):
    """Ask only the specified recorder for its ONVIF media profiles."""
    with onvif_device(ip, port, user, password) as device:
        media = device.create_media_service()
        sources = {}
        for profile in media.GetProfiles():
            source = getattr(profile.VideoSourceConfiguration, 'SourceToken', None)
            if source and profile.VideoEncoderConfiguration:
                sources.setdefault(source, []).append(profile)
        if len(sources) < count:
            raise ValueError('Not enough independent video sources')

        def stream(profile):
            response = media.GetStreamUri({
                'StreamSetup': {'Stream': 'RTP-Unicast', 'Transport': {'Protocol': 'RTSP'}},
                'ProfileToken': profile.token,
            })
            uri = urlsplit(response.Uri)
            if uri.scheme != 'rtsp' or uri.hostname not in (ip, '0.0.0.0'):
                raise ValueError('Unexpected stream host')
            return (uri.port or 554, uri.path + ('?' + uri.query if uri.query else ''))

        def pixels(profile):
            size = profile.VideoEncoderConfiguration.Resolution
            return size.Width * size.Height

        channels = []
        for profiles in list(sources.values())[:count]:
            profiles.sort(key=pixels, reverse=True)
            main = stream(profiles[0])
            sub = stream(profiles[-1]) if len(profiles) > 1 else main
            channels.append((main, sub))
        return channels


def stream_urls(camera):
    link = db.session.get(SpcChannel, camera.id)
    if not link:
        raise ValueError('Unlinked SPC channel')
    data = json.loads(vault().decrypt(link.recorder.credentials))
    user = quote(data['user'], safe='')
    password = quote(data['password'], safe='')
    return tuple(f"rtsp://{user}:{password}@{data['ip']}:{port}{path}"
                 for port, path in data['streams'][link.position])


def register(form, engine):
    def result(message, level='error'):
        flash(message, level)
        return redirect(url_for('cameras'))

    name = form.get('name', '').strip()
    cloud = form.get('spc_cloud_id', '').strip()
    verify = form.get('spc_verification', '').strip()
    mode = form.get('spc_mode')
    if not name or len(name) > 85 or mode not in ('cloud', 'onvif', 'rtsp'):
        return result('Nama atau metode koneksi SPC tidak valid.')
    selected = None
    if form.get('spc_id'):
        if not form['spc_id'].isdecimal() or mode == 'cloud':
            return result('Pilih metode LAN untuk menghubungkan SPC.')
        selected = db.session.get(SpcRecorder, int(form['spc_id']))
        if not selected or selected.channels or selected.mode != 'cloud':
            return result('Pilih SPC yang belum memiliki kanal video.')
        saved = json.loads(vault().decrypt(selected.credentials))
        cloud, verify = saved['cloud_id'], saved['verification']
    if cloud or verify or mode == 'cloud':
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,80}', cloud) or not re.fullmatch(r'[!-~]{4,80}', verify):
            return result('Isi Cloud ID dan kode verifikasi SPC secara berpasangan.')
    try:
        count = int(form.get('channel_count', ''))
        group = int(form['group_id']) if form.get('group_id') else None
    except ValueError:
        return result('Jumlah kanal atau grup tidak valid.')
    if count not in (1, 4, 8, 16, 32) or (group is not None and not db.session.get(CameraGroup, group)):
        return result('Jumlah kanal atau grup tidak tersedia.')

    data = dict(cloud_id=cloud, verification=verify)
    streams = []
    if mode != 'cloud':
        user, password = form.get('user', '').strip(), form.get('code', '')
        try:
            ip = ipaddress.IPv4Address(form.get('ip', '').strip())
            port = int(form.get('port', ''))
        except ValueError:
            return result('Masukkan IPv4 LAN dan port NVR yang valid.')
        if not any(ip in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
            return result('Gunakan alamat IPv4 privat NVR kantor.')
        if not 1 <= port <= 65535 or not user or not password:
            return result('Periksa port, nama pengguna dan kata sandi NVR.')
        data.update(ip=str(ip), user=user, password=password)
        if mode == 'rtsp':
            main = form.get('spc_path', '').strip()
            sub = form.get('spc_sub', '').strip() or main
            for path in (main, sub):
                if (not path.startswith('/') or path.startswith('//') or len(path) > 500
                        or re.search(r'[\s@#\\{}]', path.replace('{ch}', ''))
                        or (count > 1 and '{ch}' not in path)):
                    return result('Gunakan path RTSP dari manual SPC, dimulai / dan berisi {ch} untuk beberapa kanal.')
            streams = [((port, main.replace('{ch}', str(i))), (port, sub.replace('{ch}', str(i))))
                       for i in range(1, count + 1)]

    identity = cloud or f"lan:{data['ip']}"
    fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    device = selected or SpcRecorder.query.filter_by(fingerprint=fingerprint).first()
    if device and (device.channels or mode == 'cloud'):
        return result('SPC ini sudah terdaftar. Untuk menambahkan video pada data Cloud ID, pilih metode LAN.')
    key = vault()
    if device and json.loads(key.decrypt(device.credentials))['verification'] != verify:
        return result('Kode tidak sesuai dengan data SPC yang tersimpan.')
    if device and 'group_id' not in form:
        group = device.group_id
    if mode == 'onvif':
        try:
            data['onvif_port'] = port
            streams = get_profiles(data['ip'], port, user, password, count)
        except Exception:
            return result('Profil ONVIF tidak tersedia untuk jumlah kanal ini. Periksa port ONVIF dan akun NVR, atau gunakan path RTSP resmi.')
    data['streams'] = streams
    if not device:
        device = SpcRecorder(fingerprint=fingerprint)
        db.session.add(device)
    device.name = name
    device.cloud_hint = ('****' + cloud[-4:]) if cloud else ''
    device.assign_group(group)
    device.credentials = key.encrypt(json.dumps(data).encode())
    device.mode = mode
    device.channel_count = count
    created = []
    try:
        db.session.flush()
        for index in range(len(streams)):
            ref = f'SPC-{device.id}-CH{index+1:02d}'
            cam = Camera(name=f'{name} - CH {index+1:02d}', serial_number=ref, group_id=group,
                         cloud_brand='SPC NVR', stream_url=f'spc://{device.id}/{index+1}',
                         is_recording='is_recording' in form)
            db.session.add(cam)
            db.session.flush()
            db.session.add(SpcChannel(camera_id=cam.id, recorder=device, position=index))
            created.append(cam.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return result('Pendaftaran SPC bertabrakan dengan data yang sudah ada.')
    if not created:
        return result('Data SPC tersimpan lokal. Koneksi cloud belum diverifikasi dan belum ada video.', 'success')
    if 'is_recording' in form:
        for camera_id in created:
            engine.start_camera(camera_id)
    return redirect(url_for('cctv_viewer', cam_id=created[0], spc_id=device.id))

"""Offline smoke check using a fresh in-memory database, without camera threads."""
import os
from unittest.mock import patch

os.environ["XVR_DATABASE_URI"] = "sqlite://"
os.environ["XVR_SECURE_COOKIE"] = "1"
with patch("engine.recorder.EngineManager._cleanup_loop", return_value=None):
    from app import app, db, User, Camera, engine_manager

app.config["TESTING"] = True
password = os.urandom(24).hex()
result = app.test_cli_runner().invoke(args=["init-admin", "--username", "pilot"],
                                     input=f"{password}\n{password}\n")
assert result.exit_code == 0, result.output
with app.app_context():
    assert User.query.one().password != password

client = app.test_client()
base = "https://localhost"
assert client.get("/", base_url=base).status_code == 302
assert client.get("/login", base_url=base).status_code == 200
assert "api_auth_google" not in app.view_functions
form = dict(username="pilot", password=password)
assert client.post("/login", base_url=base, data=form,
                   headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
response = client.post("/login", base_url=base, data=form)
assert response.status_code == 302 and "Secure" in response.headers["Set-Cookie"]
for path in ["/", "/cameras", "/camera-groups", "/cctv-viewer", "/api/camera_statuses"]:
    response = client.get(path, base_url=base)
    assert response.status_code == 200 and response.cache_control.no_store, path
# Register sample channels without opening a stream or connecting to any device.
with patch.object(engine_manager, "start_camera") as start:
    response = client.post("/api/nvr/adopt", base_url=base, data={
        "name": "Test NVR", "ip": "192.0.2.10", "channel_count": 4, "user": "viewer",
        "code": os.urandom(12).hex(),
    })
    assert response.status_code == 302
    start.assert_not_called()
with app.app_context():
    assert Camera.query.count() == 4 and not Camera.query.filter_by(is_recording=True).count()
assert len(client.get("/api/camera_statuses", base_url=base).get_json()) == 4
assert client.get("/", base_url=base).status_code == 200
print("Pilot smoke check passed")

from tempfile import TemporaryDirectory
from types import SimpleNamespace
from models import SpcChannel, SpcRecorder
from engine.spc import stream_urls

with TemporaryDirectory() as tmp, patch.object(app, 'instance_path', tmp):
    def adopt(**kwargs):
        form = dict(brand='spc', name='Mock recorder', channel_count=4, spc_mode='cloud',
                    spc_cloud_id='EXAMPLE-001', spc_verification='TEST-CODE')
        return client.post('/api/nvr/adopt', base_url=base, data={**form, **kwargs})

    assert adopt(spc_verification='').status_code == 302
    with app.app_context():
        assert not SpcRecorder.query.count()
    assert adopt().status_code == 302
    assert adopt().status_code == 302
    with app.app_context():
        device = SpcRecorder.query.one()
        assert not device.channels and Camera.query.count() == 4
        assert b'TEST-CODE' not in device.credentials
    lan = dict(ip='10.0.0.9', port=554, user='viewer', code='example@pass#',
               spc_mode='rtsp', spc_path='/example/{ch}/main', spc_sub='/example/{ch}/sub')
    assert adopt(**lan, spc_verification='invalid').location.endswith('/cameras')
    assert adopt(**dict(lan, spc_path='/no_channel')).location.endswith('/cameras')
    assert '/cctv-viewer' in adopt(**lan).location
    with app.app_context():
        assert len(SpcRecorder.query.one().channels) == 4
        ids = [c.camera_id for c in SpcChannel.query.order_by(SpcChannel.position)]
        main, sub = stream_urls(db.session.get(Camera, ids[2]))
        assert main == 'rtsp://viewer:example%40pass%23@10.0.0.9:554/example/3/main'
        assert sub.endswith('/3/sub')
    page = client.get('/cameras', base_url=base).data
    assert b'SPC NVR / DVR' in page and b'EXAMPLE-001' not in page
    assert b'TEST-CODE' not in page and b'example@pass' not in page
    for camera_id in ids:
        client.post(f'/api/camera/delete/{camera_id}', base_url=base)
    with app.app_context():
        assert not SpcChannel.query.count()
        recorder_id = SpcRecorder.query.one().id
    client.post(f'/api/spc/{recorder_id}/remove', base_url=base)
    with app.app_context():
        assert SpcRecorder.query.count() == 0

    with patch('onvif.ONVIFCamera') as factory:
        media = factory.return_value.create_media_service.return_value
        media.GetProfiles.return_value = [SimpleNamespace(
            token='profile', VideoSourceConfiguration=SimpleNamespace(SourceToken='A'),
            VideoEncoderConfiguration=SimpleNamespace(Resolution=SimpleNamespace(Width=640, Height=480)))]
        media.GetStreamUri.return_value.Uri = 'rtsp://10.0.0.9:8554/stream1'
        settings = dict(lan, spc_mode='onvif', port=80, channel_count=1)
        assert '/cctv-viewer' in adopt(**settings).location
        with app.app_context():
            url, _ = stream_urls(db.session.get(Camera, SpcChannel.query.one().camera_id))
            assert url.endswith('@10.0.0.9:8554/stream1')
print("SPC smoke check passed")

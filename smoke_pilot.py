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

from app import migrate_viewer_roles
from werkzeug.security import generate_password_hash

removed = ['/mobile', '/playback', '/storage-settings', '/floor-plans',
           '/e-map-viewer', '/incident-logs', '/cloud-integration']
for path in removed:
    assert client.get(path, base_url=base).status_code == 404, path
for path in ['/', '/users', '/cctv-viewer', '/cameras', '/camera-groups', '/resource-nuvra']:
    page = client.get(path, base_url=base)
    assert page.status_code == 200
    assert all(old.encode() not in page.data for old in removed), path
    assert b'mobile_viewer' not in page.data
assert client.post('/users', base_url=base, data={'role':'mobile_viewer'}).status_code == 400
assert client.post('/api/user/edit/1', base_url=base, data={'role':'mobile_admin'}).status_code == 400
with app.app_context():
    db.session.add(User(username='legacy', password=generate_password_hash(password), role='mobile_viewer'))
    db.session.commit()
    migrate_viewer_roles()
    migrate_viewer_roles()
    assert User.query.filter_by(username='legacy').one().role == 'user'
    assert User.query.filter_by(username='pilot').one().role == 'admin'
for name, target in [('legacy','/cctv-viewer'), ('pilot','/')]:
    phone = app.test_client()
    response = phone.post('/login', base_url=base, headers={'User-Agent':'Android Mobile'},
                          data={'username':name, 'password':password})
    assert response.location == target
    if name == 'legacy':
        assert phone.get('/users', base_url=base).location == '/cctv-viewer'
        assert phone.get('/cctv-viewer', base_url=base).status_code == 200
with app.app_context():
    User.query.filter_by(username='legacy').delete()
    db.session.commit()
print("Navigation and role check passed")

from tempfile import TemporaryDirectory
from types import SimpleNamespace
from models import SpcChannel, SpcRecorder, CameraGroup, SpcGroup
from engine.spc import stream_urls

with TemporaryDirectory() as tmp, patch.object(app, 'instance_path', tmp):
    def adopt(**kwargs):
        form = dict(brand='spc', name='Mock recorder', channel_count=4, spc_mode='cloud',
                    spc_cloud_id='EXAMPLE-001', spc_verification='TEST-CODE')
        return client.post('/api/nvr/adopt', base_url=base, data={**form, **kwargs})

    assert adopt(spc_verification='').status_code == 302
    with app.app_context():
        assert not SpcRecorder.query.count()
    with app.app_context():
        db.session.add_all([CameraGroup(name='East'), CameraGroup(name='West')])
        db.session.commit()
    assert adopt(group_id=1).status_code == 302
    assert adopt().status_code == 302
    with app.app_context():
        assert SpcRecorder.query.one().group_id == 1
    assert client.post('/api/spc/1/group', base_url=base, data={'group_id':999}).status_code == 404
    assert client.post('/api/spc/1/group', base_url=base, data={'group_id':2}).status_code == 302
    page = client.get('/cameras', base_url=base).data
    assert b'Hubungkan ONVIF' in page and b'****-001' in page and b'TEST-CODE' not in page
    assert page.index(b'<tbody') < page.index(b'****-001') < page.index(b'</tbody>')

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
        assert Camera.query.filter_by(group_id=2).count() == 4
        ids = [c.camera_id for c in SpcChannel.query.order_by(SpcChannel.position)]
        main, sub = stream_urls(db.session.get(Camera, ids[2]))
        assert main == 'rtsp://viewer:example%40pass%23@10.0.0.9:554/example/3/main'
        assert sub.endswith('/3/sub')
    page = client.get('/cameras', base_url=base).data
    assert b'SPC NVR / DVR' in page and b'EXAMPLE-001' not in page
    assert b'TEST-CODE' not in page and b'example@pass' not in page
    assert client.post('/api/spc/1/group', base_url=base, data={'group_id':1}).status_code == 302
    catalog = client.get('/api/camera_statuses?viewer=1', base_url=base).get_json()
    assert len([c for c in catalog['cameras'] if c['recorderId'] == 1 and c['groupId'] == 1]) == 4
    assert client.post('/api/camera-groups/delete/1', base_url=base).status_code == 302
    with app.app_context():
        assert SpcRecorder.query.one().group_id is None and SpcGroup.query.count() == 0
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
        assert adopt(group_id=2).status_code == 302
        with app.app_context():
            recorder_id = SpcRecorder.query.one().id
        settings = dict(lan, spc_mode='onvif', port=80, channel_count=1, spc_id=recorder_id,
                        spc_cloud_id='', spc_verification='')
        assert '/cctv-viewer' in adopt(**settings).location
        with app.app_context():
            url, _ = stream_urls(db.session.get(Camera, SpcChannel.query.one().camera_id))
            assert url.endswith('@10.0.0.9:8554/stream1')
        from engine import spc
        def status():
            return client.get('/api/camera_statuses?devices=1', base_url=base).get_json()['recorders'][str(recorder_id)]
        assert status() in ('checking', 'connected')
        assert spc._checks[recorder_id][2].result(timeout=5) == 'connected'
        assert status() == 'connected'
        factory.return_value.devicemgmt.GetDeviceInformation.side_effect = OSError('unavailable')
        spc._checks.clear()
        status()
        assert spc._checks[recorder_id][2].result(timeout=5) == 'failed'
        assert status() == 'failed'
        assert client.get('/cctv-viewer?spc_id=1', base_url=base).status_code == 200
        with app.app_context():
            assert SpcRecorder.query.one().group_id == 2
    from pathlib import Path
    import time
    with patch('engine.recorder.TEMP_DIR', tmp):
        engine_manager.statuses[123] = 'Live'
        engine_manager.stream_started[123] = time.time() - 1
        assert engine_manager.get_status(123) == 'Connecting...'
        frame = Path(tmp) / 'cam_123.jpg'
        frame.write_bytes(engine_manager.get_connecting_frame(0))
        assert engine_manager.get_status(123) == 'Live'
        os.utime(frame, (time.time()-10, time.time()-10))
        engine_manager.stream_started[123] = time.time() - 15
        assert engine_manager.get_status(123) == 'Reconnecting...'
print("SPC smoke check passed")

# A 16-tile wall must request all 16 streams, including idle channels.
with app.app_context():
    wall = [Camera(name=f'Test {i}', stream_url='rtsp://example.invalid/test') for i in range(16)]
    db.session.add_all(wall)
    db.session.commit()
    ids = [camera.id for camera in wall]
endpoint = '/api/viewer/frames?ids='
assert app.test_client().get(endpoint + '1', base_url=base).status_code == 302
with TemporaryDirectory() as tmp, patch('engine.recorder.TEMP_DIR', tmp), patch.object(engine_manager, 'start_camera') as start:
    assert client.get(endpoint + '1,abc', base_url=base).status_code == 400
    assert client.get(endpoint + '1,' * 25 + '2', base_url=base).status_code == 400
    start.assert_not_called()
    url = endpoint + ','.join(map(str, ids))
    assert client.get(url, base_url=base).data == b''
    assert {call.args[0] for call in start.call_args_list} == set(ids)
    samples = {}
    for i, key in enumerate(ids):
        engine_manager.statuses[key] = 'Live'
        engine_manager.stream_started[key] = time.time() - 1
        samples[key] = engine_manager.get_connecting_frame(i)
        (Path(tmp) / f'cam_{key}.jpg').write_bytes(samples[key])
    response = client.get(url, base_url=base)
    assert response.cache_control.no_store
    offset = 0
    for part in response.headers['X-Frames'].split(','):
        key, size = map(int, part.split(':'))
        assert response.data[offset:offset + size] == samples.pop(key)
        offset += size
    assert not samples and offset == len(response.data)
    stamps = {int(part.split(':')[0]): stamp.split(':')[0]
              for part, stamp in zip(response.headers['X-Frames'].split(','),
                                     response.headers['X-Frame-Times'].split(','))}
    since = '&since=' + ','.join(stamps[k] for k in ids)
    assert client.get(url + since, base_url=base).data == b''
    # Only channel four changes, then a partial response while it restarts.
    key = ids[3]
    frame = Path(tmp) / f'cam_{key}.jpg'
    os.utime(frame, (time.time(), time.time() + 0.01))
    changed = client.get(url + since, base_url=base)
    assert changed.headers['X-Frames'] == f'{key}:{frame.stat().st_size}'
    engine_manager.statuses[key] = 'Reconnecting...'
    partial = client.get(url, base_url=base)
    assert len(partial.headers['X-Frames'].split(',')) == 15
    with patch.dict(engine_manager.cameras, {key: object()}):
        engine_manager.last_accessed[key] = time.time() - 20
        client.get(f'/api/camera_statuses?viewer=1&watch={key}', base_url=base)
        assert not engine_manager._idle(key)
print("16-channel wall check passed")

# A slow wall request may outlast the old four-second viewer timeout.
from threading import Event
import sys
key = ids[0]
engine_manager.last_accessed[key] = time.time() - 7
assert not engine_manager._idle(key)
engine_manager.last_accessed[key] = time.time() - 14
assert engine_manager._idle(key)
# Popen is shared by the recorder and MediaMTX. Stub relay setup so the
# offline check never launches or contacts the site's configured relay.
with (
    patch.object(engine_manager.relay, 'path', return_value='cam_test') as relay_path,
    patch("engine.recorder.subprocess.Popen") as launch,
    patch("engine.recorder.shutil.which", return_value=sys.executable),
):
    engine_manager._ffmpeg_loop(key, Event())
    launch.assert_not_called()
    relay_path.assert_not_called()
    assert engine_manager.get_status(key) == "Standby (Idle)"
    stop = Event()
    engine_manager.last_accessed[key] = time.time()
    def started(*args, **kwargs):
        stop.set()
        return launch.return_value
    launch.side_effect = started
    launch.return_value.poll.return_value = None
    engine_manager._ffmpeg_loop(key, stop)
    launch.assert_called_once()
    cmd = launch.call_args.args[0]
    if engine_manager.relay.host:
        relay_path.assert_called_once()
        assert cmd[cmd.index('-i') + 1].endswith('/cam_test')
    else:
        relay_path.assert_not_called()
    assert cmd[cmd.index('-vf') + 1].startswith('fps=4,scale=')
    launch.return_value.terminate.assert_called_once()
    assert key not in engine_manager.ffmpeg_procs
print("On-demand stream check passed")

from engine.resources import ResourceMonitor, level
assert [level(n) for n in (49.9, 50, 79.9, 80)] == ['Normal', 'Standar', 'Standar', 'Tinggi']
assert app.test_client().get('/api/resource-nuvra', base_url=base).status_code == 302
assert client.get('/resource-nuvra', base_url=base).status_code == 200
result = client.get('/api/resource-nuvra', base_url=base)
assert result.cache_control.no_store and result.get_json()['cores']
summary = client.get('/api/resource-nuvra?summary=1', base_url=base)
assert summary.cache_control.no_store
assert set(summary.get_json()) == {'cpu', 'cores', 'ffmpeg', 'active', 'level'}
assert b'meter-summary' in client.get('/cctv-viewer', base_url=base).data
with app.app_context():
    User.query.one().role = 'user'
    db.session.commit()
assert b'meter-summary' not in client.get('/cctv-viewer', base_url=base).data
for path in ['/resource-nuvra', '/api/resource-nuvra', '/api/resource-nuvra?summary=1']:
    assert client.get(path, base_url=base).status_code in (302, 403)
monitor = ResourceMonitor()
engine = SimpleNamespace(ffmpeg_procs={1: SimpleNamespace(pid=42, poll=lambda: None)})
with patch('engine.resources.psutil.Process') as process, patch('engine.resources.time.monotonic', side_effect=[1, 3]), patch('engine.resources.cpu_ticks', side_effect=[[(1,0),(1,0)], [(3,1),(3,2)]]):
    process.return_value.cpu_times.side_effect = [SimpleNamespace(user=i, system=0) for i in (2,3)]
    assert monitor.sample(engine)['cpu'] is None
    sample = monitor.sample(engine)
    assert sample['cpu'] == 75 and sample['cores'] == [50, 100]
    assert sample['ffmpeg'] == 25 and sample['processes'][0]['cpu'] == 25
print("Resource Nuvra check passed")

# The operator can negotiate existing camera IDs but cannot set a source URL.
from app import relay
from engine.streaming import source_for
sample = SimpleNamespace(stream_url='rtsp://example.invalid/main/x', sub_stream_url=None)
assert source_for(sample, 'sub') == ('sub', 'rtsp://example.invalid/sub/x')
assert source_for(sample, 'main') == ('main', sample.stream_url)
endpoint = f'/api/rtc/{key}/sub'
offer = dict(base_url=base, data=b'v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n', content_type='application/sdp')
assert app.test_client().post(endpoint, **offer).status_code == 302
with patch.object(relay, 'host', '127.0.0.1'), patch.object(relay, 'path', return_value='cam1_main'), patch.object(relay, 'call') as call:
    call.return_value = SimpleNamespace(status_code=201, content=b'v=0', text='v=0',
                                        headers={'Location':'/cam1_main/whep/example-session'})
    assert client.post(endpoint, base_url=base, data={'source':'custom'}).status_code == 400
    assert client.post('/api/rtc/999999/main', **offer).status_code == 404
    result = client.post(endpoint, **offer)
    assert result.status_code == 200 and b'rtsp://' not in result.data
    token = result.get_json()['session']
    assert client.post('/api/rtc/close', base_url=base, data='invalid').status_code == 400
    assert client.post('/api/rtc/close', base_url=base, data=token).status_code == 204
    assert call.call_args.args == ('DELETE','cam1_main/whep/example-session')
with patch.object(relay,'_start'), patch.object(relay,'call') as call:
    for _ in range(2):
        relay.path(77,'main',sample.stream_url)
    assert call.call_count == 1 and call.call_args.kwargs['json']['sourceOnDemand']
    relay.forget(77)
with app.app_context():
    User.query.one().role = 'admin'
    db.session.commit()
with patch.object(relay, 'active', return_value={key}):
    center = client.get('/api/camera_statuses?center=1', base_url=base).get_json()
    assert center['statuses'][str(key)].startswith('Live')
    assert center['rtc'] == [key]
    page = client.get('/', base_url=base)
    assert b'Command Center UNEJ' in page.data and b'rtsp://' not in page.data
print('WebRTC and Command Center check passed')

from engine.health import StreamHealth, notice
import time
assert [notice(n) for n in (49, 50, 69, 70, 71, 100)] == [
    'Device perlu diganti', 'Perlu pemeriksaan', 'Perlu pemeriksaan',
    'Performa masih baik', 'High performance', 'High performance']
meter = StreamHealth()
now = time.monotonic()
for i in range(10):
    meter.observe({key: 'Live' if i < 7 else 'Reconnecting...', -1: 'Standby (Idle)'}, now-50+i*5)
    if i == 4:
        assert meter.report()[key]['score'] is None
assert meter.report()[key]['score'] == 70 and -1 not in meter.report()
with patch('engine.health.health.report', return_value=meter.report()), patch('engine.spc.connection_states', return_value={}):
    assert client.get('/camera-health', base_url=base).status_code == 200
    report = client.get('/api/camera_statuses?health=1', base_url=base)
    assert report.status_code == 200 and b'rtsp://' not in report.data and b'password' not in report.data
    rows = report.get_json()['cameras']
    assert next(c for c in rows if c['id'] == key)['health']['score'] == 70
    view = client.get('/api/camera_statuses?viewer=1', base_url=base).get_json()
    assert view['health'][str(key)]['score'] == 70
meter.observe({}, now+301)
assert not meter.report()
with patch.object(relay, 'readers', return_value={key}), patch.object(relay, 'active', return_value=set()):
    view = client.get('/api/camera_statuses?viewer=1', base_url=base).get_json()
    assert view['statuses'][str(key)] == 'Reconnecting...'
print('Camera health checks passed')

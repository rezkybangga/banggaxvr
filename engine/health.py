"""Server-side stream availability, never an estimate of hardware lifetime."""
from collections import deque
import threading
import time

from models import Camera, CameraGroup, SpcChannel, SpcRecorder, db


def notice(score):
    if score is None:
        return 'Belum cukup data'
    if score < 50:
        return 'Device perlu diganti'
    if score < 70:
        return 'Perlu pemeriksaan'
    if score == 70:
        return 'Performa masih baik'
    return 'High performance'


class StreamHealth:
    """Sample once per server, independently of polling frequency and viewer count."""
    def __init__(self):
        self.history = {}
        self.starting = {}
        self.lock = threading.Lock()
        self.running = False

    def forget(self, camera_id):
        with self.lock:
            self.history.pop(camera_id, None)
            self.starting.pop(camera_id, None)

    def observe(self, states, now):
        with self.lock:
            for key in list(self.history):
                samples = self.history[key]
                while samples and now - samples[0][0] >= 300:
                    samples.popleft()
                if not samples:
                    del self.history[key]
            for key in list(self.starting):
                if key not in states:
                    self.starting.pop(key)
            for key, state in states.items():
                live = state.startswith('Live')
                if not live and state not in ('Connecting...', 'Error', 'Reconnecting...'):
                    self.starting.pop(key, None)
                    continue
                # Don't count initial negotiation or a single startup failure.
                started = self.starting.setdefault(key, now)
                if not live and now - started < 10:
                    continue
                if live:
                    self.starting[key] = min(started, now - 10)
                self.history.setdefault(key, deque(maxlen=60)).append((now, live))

    def report(self):
        now = time.monotonic()
        result = {}
        with self.lock:
            for key, history in self.history.items():
                samples = [(t, ok) for t, ok in history if now-t < 300]
                if not samples:
                    continue
                n = len(samples)
                good = sum(ok for _, ok in samples)
                score = round(100 * good / n, 1) if n >= 6 else None
                result[key] = dict(score=score, notice=notice(score), samples=n, good=good,
                                   age=int(now - samples[-1][0]))
        return result

    def start(self, engine):
        with self.lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, args=(engine,), daemon=True, name='stream-health').start()

    def _run(self, engine):
        while True:
            try:
                rtc = engine.relay.active()
                readers = engine.relay.readers()
                running = {key for key, worker in engine.cameras.copy().items() if worker.is_alive()}
                active = running | rtc | readers | {
                    key for key, last in engine.last_accessed.copy().items()
                    if time.time() - last <= 12
                }
                states = {key: 'Live' if key in rtc else engine.get_status(key) for key in active}
                for key in readers - rtc:
                    if not states[key].startswith('Live'):
                        states[key] = 'Reconnecting...'
                self.observe(states, time.monotonic())
            except Exception as exc:
                engine.app.logger.warning('Health sampling failed (%s)', type(exc).__name__)
            time.sleep(5)


health = StreamHealth()


def inventory(status, rtc):
    from engine.spc import connection_states, profile_specs
    devices = connection_states()
    specs = profile_specs()
    scores = health.report()
    rows = (db.session.query(Camera.id, Camera.name, Camera.cloud_brand, Camera.group_id,
                             CameraGroup.name, Camera.is_ptz_enabled, Camera.is_recording,
                             Camera.sub_stream_url.isnot(None), SpcChannel.position,
                             SpcRecorder.id, SpcRecorder.mode, SpcRecorder.name)
            .outerjoin(CameraGroup, CameraGroup.id == Camera.group_id)
            .outerjoin(SpcChannel, SpcChannel.camera_id == Camera.id)
            .outerjoin(SpcRecorder, SpcRecorder.id == SpcChannel.recorder_id)
            .order_by(Camera.id).all())
    result = []
    for key, name, brand, gid, group, ptz, recording, sub, position, rid, mode, recorder in rows:
        profiles = specs.get(rid, [])
        streams = profiles[position] if position is not None and position < len(profiles) else []
        result.append(dict(id=key, name=name, group=group or 'Tanpa grup', groupId=gid,
                           brand=brand or 'Kamera', ptz=ptz, recording=recording,
                           sub=bool(sub) if rid is None else None, profiles=streams,
                           recorder=recorder, channel=position+1 if position is not None else None,
                           protocol=(mode or 'RTSP').upper(), connection=devices.get(rid),
                           status=status(key), rtc=key in rtc, health=scores.get(key)))
    return result

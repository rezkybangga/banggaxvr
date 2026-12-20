"""Optional MediaMTX relay. One single-worker Gunicorn instance per site."""
import atexit
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

import requests


def reader_key(password):
    return hashlib.sha256(('read:' + password).encode()).hexdigest()


def config(host, password):
    return {
        'logLevel': 'error', 'api': True, 'apiAddress': '127.0.0.1:19897',
        'rtspAddress': '127.0.0.1:18554', 'rtspTransports': ['tcp'],
        'webrtcAddress': '127.0.0.1:19889',
        'webrtcLocalUDPAddress': f'{host}:18189',
        'webrtcIPsFromInterfaces': False, 'webrtcAdditionalHosts': [host],
        'rtmp': False, 'hls': False, 'srt': False, 'moq': False,
        'authInternalUsers': [
            {'user': user, 'pass': password if action == 'api' else reader_key(password), 'ips': ['127.0.0.1'],
             'permissions': [{'action': action}]}
            for user, action in [('control', 'api'), ('viewer', 'read')]
        ],
        'paths': {}
    }


class Relay:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.binary = self.directory / ('mediamtx.exe' if os.name == 'nt' else 'mediamtx')
        self.host = None
        try:
            host = ipaddress.IPv4Address((self.directory / 'media-ip').read_text().strip())
            if host.is_private and not host.is_unspecified and self.binary.is_file():
                self.host = str(host)
        except (OSError, ValueError):
            pass
        self.lock = threading.Lock()
        self.proc = None
        self.paths = {}
        self.secret = secrets.token_hex(24)
        self.retry = 0
        self.sampled = 0
        self.live = set()
        self.counters = {}
        atexit.register(self.close)

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def call(self, method, path, *, whep=False, timeout=2, **kwargs):
        port, user = (19889, 'viewer') if whep else (19897, 'control')
        with requests.Session() as client:
            client.trust_env = False
            response = client.request(method, f'http://127.0.0.1:{port}/{path}',
                                      auth=(user, reader_key(self.secret) if whep else self.secret), timeout=timeout,
                                      allow_redirects=False, **kwargs)
            response.raise_for_status()
            return response

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        if not self.host or time.monotonic() < self.retry:
            raise RuntimeError('Relay unavailable')
        self.retry = time.monotonic() + 15
        self.paths.clear()
        self.counters.clear()
        self.live = set()
        with tempfile.NamedTemporaryFile('w', suffix='.yml', dir=self.directory,
                                         delete=False) as file:
            json.dump(config(self.host, self.secret), file)
        try:
            self.proc = subprocess.Popen([str(self.binary), file.name], cwd=self.directory,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env={k: v for k, v in os.environ.items()
                                         if k.upper() in ('PATH', 'HOME', 'SYSTEMROOT', 'TEMP', 'TMP')})
            for _ in range(40):
                time.sleep(.05)
                if self.proc.poll() is not None:
                    break
                try:
                    self.call('GET', 'v3/paths/list', timeout=.3)
                    return
                except requests.RequestException:
                    pass
            self.close()
            raise RuntimeError('Relay startup failed')
        finally:
            Path(file.name).unlink(missing_ok=True)

    def path(self, camera_id, quality, source):
        parsed = urlsplit(source)
        if parsed.scheme != 'rtsp' or not parsed.hostname or quality not in ('main', 'sub'):
            raise ValueError('Invalid source')
        name = f'cam{camera_id}_{quality}'
        with self.lock:
            self._start()
            if self.paths.get(name) != source:
                action = 'replace' if name in self.paths else 'add'
                self.call('POST', f'v3/config/paths/{action}/{name}', json={
                    'source': source, 'sourceOnDemand': True, 'rtspTransport': 'tcp',
                    'sourceOnDemandStartTimeout': '9s', 'sourceOnDemandCloseAfter': '12s'
                })
                self.paths[name] = source
        return name

    def rtsp(self, camera_id, quality, source):
        if not self.host:
            return source
        try:
            name = self.path(camera_id, quality, source)
            return f'rtsp://viewer:{reader_key(self.secret)}@127.0.0.1:18554/{name}'
        except (OSError, RuntimeError, ValueError):
            return source

    def forget(self, camera_id):
        with self.lock:
            for quality in ('main', 'sub'):
                name = f'cam{camera_id}_{quality}'
                if name in self.paths:
                    try:
                        self.call('DELETE', f'v3/config/paths/delete/{name}')
                        self.paths.pop(name)
                    except requests.RequestException:
                        pass

    def readers(self):
        """Channels with WebRTC readers, even when video bytes stop arriving."""
        if not self.proc or self.proc.poll() is not None:
            return set()
        return {int(name[3:].split('_')[0]) for name in self.counters.copy()}

    def active(self):
        if not self.proc or self.proc.poll() is not None:
            return set()
        now = time.monotonic()
        if now - self.sampled < 1.5:
            return self.live
        self.sampled = now
        active, counters = set(), {}
        try:
            rows = self.call('GET', 'v3/paths/list?itemsPerPage=5000', timeout=1).json()['items']
            for row in rows:
                name = row['name']
                match = re.fullmatch(r'cam(\d+)_(main|sub)', name)
                if not match or not any('webrtc' in r['type'].lower() for r in row.get('readers') or []):
                    continue
                count = row.get('bytesReceived', 0)
                before, last = self.counters.get(name, (count, -100))
                if count > before:
                    last = now
                counters[name] = count, last
                if now-last < 6:
                    active.add(int(match[1]))
        except (requests.RequestException, KeyError, TypeError, ValueError):
            pass
        self.counters, self.live = counters, active
        return active

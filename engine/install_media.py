"""Run as the site user: venv/bin/python -m engine.install_media --ip LAN_IP"""
import argparse
import hashlib
import ipaddress
import os
from pathlib import Path
import platform
import shutil
import socket
import tarfile
from tempfile import TemporaryDirectory
import urllib.request

from engine.media import Relay

VERSION = 'v1.22.1'
DIGESTS = {
    'amd64': '654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13',
    'arm64': '8e87db9faa4f875a1edbae708cfc817ded30ea24a0a249a7f30ae46015d53bf7',
}


def install(root, ip, arch):
    addr = ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.ip_network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise SystemExit('Gunakan IPv4 LAN server Nuvra.')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as check:
        check.bind((ip, 0))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    binary = root / 'mediamtx'
    marker = root / 'media-ip'
    if marker.exists() and binary.is_file() and marker.read_text().strip() == ip:
        print('MediaMTX sudah diaktifkan.')
        return
    with TemporaryDirectory(dir=root) as directory:
        temp = Path(directory)
        archive = temp / 'release.tar.gz'
        package = f'mediamtx_{VERSION}_linux_{arch}.tar.gz'
        url = f'https://github.com/bluenviron/mediamtx/releases/download/{VERSION}/{package}'
        with urllib.request.urlopen(url, timeout=90) as source, archive.open('wb') as target:
            shutil.copyfileobj(source, target)
        with archive.open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != DIGESTS[arch]:
                raise SystemExit('Checksum MediaMTX tidak sesuai. Instalasi dibatalkan.')
        with tarfile.open(archive) as tar:
            member = next(m for m in tar if m.isfile() and m.name in ('mediamtx','./mediamtx'))
            with tar.extractfile(member) as source, (temp / 'mediamtx').open('wb') as target:
                shutil.copyfileobj(source, target)
        (temp / 'mediamtx').chmod(0o700)
        (temp / 'media-ip').write_text(ip)
        relay = Relay(temp)
        try:
            relay._start()
            relay.call('GET', 'v3/paths/list')
        finally:
            relay.close()
        os.replace(temp / 'mediamtx', binary)
        os.replace(temp / 'media-ip', marker)
    print(f'MediaMTX {VERSION} siap. Muat ulang Gunicorn.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--ip', help='IP LAN server, default dari sesi SSH')
    parser.add_argument('--disable', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / 'instance'
    if args.disable:
        (root / 'media-ip').unlink(missing_ok=True)
        raise SystemExit(0)
    arch = {'x86_64': 'amd64', 'aarch64': 'arm64'}.get(platform.machine())
    if platform.system() != 'Linux' or not arch or os.getuid() == 0:
        raise SystemExit('Gunakan akun situs Linux x86_64 atau arm64, tanpa sudo.')
    ssh = os.getenv('SSH_CONNECTION', '').split()
    address = args.ip or (ssh[2] if len(ssh) == 4 else None)
    if not address:
        parser.error('Tambahkan --ip dengan alamat LAN server Nuvra.')
    install(root, address, arch)

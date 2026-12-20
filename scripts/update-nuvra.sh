#!/usr/bin/env bash
# Run from the site checkout after git pull. No root privileges required.
set -eu
cd "$(dirname "$0")/.."
test "$(id -un)" = cctv || { echo 'Gunakan akun cctv.'; exit 1; }
test "$(git branch --show-current)" = deploy/nuvra || { echo 'Periksa cabang deploy/nuvra.'; exit 1; }
service=nuvra-app-cctv.service
check_service() {
    pid=$(systemctl show "$service" -p MainPID --value)
    test "$pid" -gt 1
    test "$(ps -o user= -p "$pid" | xargs)" = cctv
    ps -p "$pid" -o args= | grep -q gunicorn
}
check_service
venv/bin/python -m pip install -r requirements.txt
venv/bin/python smoke_pilot.py
case "${1:-}" in
    --media) shift; venv/bin/python -m engine.install_media "$@" ;;
    --jpeg) venv/bin/python -m engine.install_media --disable ;;
    '') ;;
    *) echo 'Pilih --media [--ip IP_LAN_SERVER] atau --jpeg'; exit 1 ;;
esac
check_service
kill -HUP "$pid"
sleep 6
systemctl is-active "$service"
curl --max-time 10 -fsS http://127.0.0.1:18081/login -o /dev/null -w 'Login HTTP %{http_code}\n'
echo 'Muat ulang Viewer. Periksa indikator pada setiap kanal.'

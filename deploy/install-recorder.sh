#!/bin/sh
# Installs or updates the recorder on Debian or Ubuntu. Run as root from a copy of this repository.
set -eu
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
here=$(cd "$(dirname "$0")/.." && pwd)
command -v python3 >/dev/null || { echo "install python3 first: apt install python3"; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "Python 3.9 or newer is needed"; exit 1; }
python3 -c 'from zoneinfo import ZoneInfo; ZoneInfo("America/Chicago")' || { echo "run: apt install tzdata"; exit 1; }
id cryptonian >/dev/null 2>&1 || useradd --system --home-dir /var/lib/cryptonian --shell /usr/sbin/nologin cryptonian
mkdir -p /opt/cryptonian
rm -rf /opt/cryptonian/cryptonian
cp -r "$here/cryptonian" /opt/cryptonian/
cp "$here/deploy/cryptonian-recorder.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable cryptonian-recorder
systemctl restart cryptonian-recorder
echo "Started. Check it in two minutes with:"
echo "  cd /opt/cryptonian && runuser -u cryptonian -- python3 -m cryptonian --db /var/lib/cryptonian/market.sqlite status"

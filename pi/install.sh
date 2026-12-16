#!/bin/sh
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo ./install.sh" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
env=/etc/allowance-pi.env
dropin=/etc/systemd/logind.conf.d/50-allowance-pi.conf

apt-get install -y python3-evdev

mkdir -p /opt/allowance-pi
rm -rf /opt/allowance-pi/allowance_pi
cp -r "$here/allowance_pi" /opt/allowance-pi/

if [ ! -f "$env" ]; then
    cp "$here/.env.example" "$env"
    echo "Created $env: fill in the values, then run this script again."
fi
chmod 600 "$env"

if grep -Eq '^BUTTON_DEVICE=.+' "$env"; then
    rm -f "$dropin"
else
    mkdir -p "$(dirname "$dropin")"
    cp "$here/deploy/50-allowance-pi.conf" "$dropin"
fi
cp "$here/deploy/allowance-pi.service" /etc/systemd/system/
systemctl daemon-reload
systemctl restart systemd-logind
systemctl enable allowance-pi >/dev/null 2>&1

if grep -Eq '^ALLOWANCE_API_URL=.+' "$env" && grep -Eq '^ALLOWANCE_DEVICE_TOKEN=.+' "$env"; then
    systemctl restart allowance-pi
    echo "Installed and running. Check it with: journalctl -u allowance-pi -f"
else
    echo "Installed, but not started: $env still needs the API URL and the device key."
fi

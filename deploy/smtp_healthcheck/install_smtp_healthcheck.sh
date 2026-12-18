#!/usr/bin/env bash
# Install and enable the monthly Hyatin SMTP health check, then run it once.
# Requires root. Reuses the Mainweb production SMTP configuration; no second key.
set -euo pipefail
[[ $EUID == 0 ]]
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -f /opt/mainweb/cookwhat-1.3.0-752085c-562cb6aa4082/scripts/smtp-healthcheck.mjs ]] || {
    echo "ERROR: smtp-healthcheck.mjs missing from Mainweb production tree" >&2; exit 1; }

install -m 0644 "$DIR/hyatin-smtp-healthcheck.service" /etc/systemd/system/hyatin-smtp-healthcheck.service
install -m 0644 "$DIR/hyatin-smtp-healthcheck.timer" /etc/systemd/system/hyatin-smtp-healthcheck.timer
systemctl daemon-reload
systemctl enable hyatin-smtp-healthcheck.timer
systemctl restart hyatin-smtp-healthcheck.timer

echo "== timer =="
systemctl is-enabled hyatin-smtp-healthcheck.timer
systemctl list-timers hyatin-smtp-healthcheck.timer --no-pager

echo "== immediate real run =="
if systemctl start hyatin-smtp-healthcheck.service; then
    echo "health check service finished OK"
else
    echo "ERROR: health check service failed" >&2
    journalctl -u hyatin-smtp-healthcheck.service -n 20 --no-pager || true
    exit 1
fi
journalctl -u hyatin-smtp-healthcheck.service -n 12 --no-pager
echo "Installed: hyatin-smtp-healthcheck.timer (monthly, 1st 09:00 Europe/Amsterdam, Persistent=true)"
echo "Manual run: sudo systemctl start hyatin-smtp-healthcheck.service"

#!/usr/bin/env bash
# Launch a timed, Tailnet-only test. Invoke as sudo from the CookWhat checkout.
set -euo pipefail

if [[ $EUID -ne 0 || ! ${SUDO_USER:-} || $SUDO_USER == root ]]; then
  echo "Run this script with sudo as the CookWhat checkout owner." >&2
  exit 1
fi
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
run=/run/cookwhat-private-beta
appuser="$SUDO_USER"
appgroup="$(id -gn "$appuser")"
worker=cookwhat-beta-private-worker
web=cookwhat-beta-private-web
model="$root/models/domain-presence/pilot-return/beta-review-policy.json"
recipes=/srv/cookwhat/recipes/1.0.1.sqlite
ort="/home/$appuser/tts/piper-venv/lib/python3.13/site-packages"
port=8443
ip="$(tailscale ip -4 | head -n1)"
dns="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
[[ "$dns" == *.ts.net && -n "$ip" && -r "$model" && -r "$recipes" && -d "$ort/onnxruntime" ]]
origin="https://$dns:$port"
install -d -m 0700 -o "$appuser" -g "$appgroup" "$run"
umask 077
tailscale cert --cert-file "$run/tls.crt" --key-file "$run/tls.key" "$dns"
chown "$appuser:$appgroup" "$run/tls.crt" "$run/tls.key"

cleanup() { systemctl stop "$web.service" "$worker.service" 2>/dev/null || true; }
trap cleanup ERR
common=(--uid="$appuser" --gid="$appgroup" --working-directory="$root"
  --property=LimitMEMLOCK=infinity --property=LimitCORE=0 --property=RuntimeMaxSec=45min
  --property=TasksMax=32 --property=UMask=0077 --property=NoNewPrivileges=yes
  --property=ProtectSystem=strict --property=PrivateTmp=yes --property=ReadWritePaths="$run")
systemd-run --unit="$worker" "${common[@]}" --property=CPUQuota=200% --property=LimitAS=2147483648 \
  --setenv=PYTHONPATH="$root:$ort" --setenv=OPENBLAS_NUM_THREADS=1 --setenv=COOKWHAT_VISION_MANIFEST="$model" \
  "$root/.venv/bin/python" "$root/deploy/vision_beta/locked_uvicorn.py" \
  backend.app.vision.jobs:service_from_environment --factory --uds "$run/vision.sock" --no-access-log
systemd-run --unit="$web" "${common[@]}" --property=CPUQuota=100% --property=LimitAS=1073741824 \
  --setenv=PYTHONPATH="$root" --setenv=COOKWHAT_VISION_SOCKET="$run/vision.sock" \
  --setenv=COOKWHAT_RECIPE_DB="$recipes" --setenv=COOKWHAT_PUBLIC=1 --setenv=COOKWHAT_BASE_PATH=/cook \
  --setenv=COOKWHAT_ACCOUNT_ORIGIN="$origin" \
  "$root/.venv/bin/python" "$root/deploy/vision_beta/locked_uvicorn.py" backend.app.web.app:app \
  --host "$ip" --port "$port" --ssl-certfile "$run/tls.crt" --ssl-keyfile "$run/tls.key" \
  --no-access-log --no-proxy-headers --no-server-header
for _ in $(seq 1 32); do
  if curl --noproxy '*' --silent --fail --max-time 2 --resolve "$dns:$port:$ip" "$origin/cook/api/v1/vision/status" | grep -q '"available":true'; then
    for unit in "$worker" "$web"; do
      pid="$(systemctl show "$unit.service" --property=MainPID --value)"
      awk '/^VmLck:/ { locked = $2 } /^VmSwap:/ { swap = $2; seen = 1 }
           END { exit !(locked > 0 && seen && swap == 0) }' "/proc/$pid/status"
    done
    printf 'Open on a phone connected to this Tailnet for the next 45 minutes\n%s/cook/\n' "$origin"
    exit 0
  fi
  sleep .5
done
journalctl -u "$worker.service" -u "$web.service" -n 25 --no-pager
cleanup
exit 1

#!/usr/bin/env bash
# Install an already tested CookWhat MVP bundle. Requires root on the Pi.
set -euo pipefail
[[ $EUID == 0 ]]
web_drop=/etc/systemd/system/cookwhat-v1.service.d/98-vision-mvp.conf
proxy_drop=/etc/systemd/system/mainweb.service.d/98-vision-mvp.conf
worker=cookwhat-vision-mvp.service
edge_drop=/etc/systemd/system/cloudflared.service.d/98-cookwhat-photo-privacy.conf
rollback() {
    rm -f -- "$web_drop" "$proxy_drop" "$edge_drop"
    systemctl daemon-reload
    systemctl restart cookwhat-v1.service mainweb.service cloudflared.service
    systemctl disable --now "$worker"
}
if [[ ${1:-} == rollback ]]; then rollback; exit; fi
if [[ ${1:-} == prepare-memory ]]; then
    boot=/boot/firmware/cmdline.txt
    [[ -f "$boot" && ! -e "$boot.cookwhat-backup" ]]
    cp -- "$boot" "$boot.cookwhat-backup"
    python3 - "$boot" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
tokens = p.read_text().split()
if not any(v.startswith("root=") for v in tokens):
    raise SystemExit("Boot command line has no root device")
options = {"cgroup_enable=memory", "cgroup_memory=1"}
tokens = [v for v in tokens if v not in options | {"cgroup_disable=memory"}]
temporary = p.with_name(p.name + ".cookwhat-new")
temporary.write_text(" ".join([*tokens, *sorted(options)]) + "\n")
temporary.replace(p)
PY
    sync "$boot"
    echo "Boot settings saved. Reboot the Pi in an approved maintenance window."
    exit
fi
grep -qw memory /sys/fs/cgroup/cgroup.controllers
[[ "$(cat /proc/sys/kernel/core_pattern)" != '|'* ]]
bundle="$(realpath "${1:?Pass the tested bundle directory}")"
build="$(cat "$bundle/BUILD_SHA")"
[[ "$build" =~ ^[0-9a-f]{40}$ ]]
(cd "$bundle" && sha256sum --quiet -c SHA256SUMS)
[[ ! -e "$web_drop" && ! -e "$proxy_drop" && ! -e "$edge_drop" ]]
recipe=/srv/cookwhat/recipes/1.2.1-1756709.sqlite
version="1.3.0-${build:0:7}"
release="/opt/cookwhat/releases/$version"
proxy="/opt/mainweb/cookwhat-$version"
[[ ! -e "$release" && ! -e "$proxy" ]]
install -d -m 0755 "$release" "$proxy"
cp -a --no-preserve=ownership "$bundle/cookwhat/." "$release/"
cp -a --no-preserve=ownership "$bundle/mainweb/." "$proxy/"
ln -s /opt/mainweb/phase-e-480e451/node_modules "$proxy/node_modules"
install -o hyatin -g hyatin -m 0600 /opt/mainweb/phase-e-480e451/.env.local "$proxy/.env.local"
chown -R hyatin:hyatin "$proxy"
chmod 0755 "$release"
chmod -R u=rwX,go=rX "$release"
cat >"/etc/systemd/system/$worker" <<EOF
[Unit]
Description=CookWhat Vision 1.3.0 private SigLIP worker
[Service]
User=cookwhat
Group=cookwhat
WorkingDirectory=$release
RuntimeDirectory=cookwhat-vision-mvp
RuntimeDirectoryMode=0700
UMask=0077
Environment=PYTHONPATH=$release/runtime COOKWHAT_VISION_MANIFEST=$release/model/beta-review-policy.json
Environment=HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OPENBLAS_NUM_THREADS=1
Environment=OTEL_PYTHON_LOGGER_PROVIDER=default_logger_provider
ExecStart=/opt/cookwhat/venv/bin/python -m uvicorn backend.app.vision.jobs:service_from_environment --factory --uds /run/cookwhat-vision-mvp/vision.sock --workers 1 --no-access-log
Restart=on-failure
RestartSec=5
CPUQuota=200%
MemoryMax=1500M
MemorySwapMax=0
TasksMax=48
LimitCORE=0
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
[Install]
WantedBy=multi-user.target
EOF
cat >"$web_drop" <<EOF
[Service]
WorkingDirectory=$release
Environment=PYTHONPATH=$release/runtime
Environment=COOKWHAT_RECIPE_DB=$recipe
Environment=COOKWHAT_VISION_SOCKET=/run/cookwhat-vision-mvp/vision.sock
Environment=COOKWHAT_VISION_VERSION=siglip2-presence-12-v1
Environment=COOKWHAT_VISION_FEEDBACK=/var/lib/cookwhat/vision-feedback.jsonl
MemorySwapMax=0
LimitCORE=0
EOF
cat >"$proxy_drop" <<EOF
[Service]
WorkingDirectory=$proxy
Environment=COOKWHAT_VISUAL_PROXY=1
MemorySwapMax=0
LimitCORE=0
ExecStart=
ExecStart=/usr/bin/node $proxy/node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 8000
EOF
install -d "$(dirname "$edge_drop")"
printf '[Service]\nMemorySwapMax=0\nLimitCORE=0\n' >"$edge_drop"
trap rollback ERR
systemctl daemon-reload
systemctl enable --now "$worker"
systemctl restart cookwhat-v1.service mainweb.service cloudflared.service
/opt/cookwhat/venv/bin/python "$release/check_vision_privacy.py" cloudflared.service mainweb.service cookwhat-v1.service "$worker"
for i in {1..35}; do
    if curl --silent --fail --max-time 2 http://127.0.0.1:8000/cook/api/v1/health >/dev/null &&
       curl --silent --fail --max-time 2 http://127.0.0.1:8000/cook/api/v1/vision/status | grep -q '"available":true'; then
        # Verify the real HTTPS origin before keeping the cutover. No test
        # feedback is submitted to the production log.
        browser="$(mktemp -d /tmp/cookwhat-mvp-acceptance.XXXXXXXX)"
        chown hyatin:hyatin "$browser"
        runuser -u hyatin -- timeout 60 chromium --headless=new --disable-gpu \
            --remote-debugging-port=18301 --user-data-dir="$browser" about:blank >"$browser/chromium.log" 2>&1 &
        browser_pid=$!
        if timeout 55 node "$bundle/acceptance/verify_vision_mvp_browser.mjs" 18301 https://hyatin.com/cook/ \
            "$(dirname "$bundle")/public-browser.json" "$bundle/acceptance/tomato.jpg" public; then
            kill "$browser_pid" 2>/dev/null || true
        else
            kill "$browser_pid" 2>/dev/null || true
            rollback
            exit 1
        fi
        printf 'CookWhat %s passed public Chromium acceptance\n' "$version"
        exit 0
    fi
    sleep 1
done
rollback
exit 1

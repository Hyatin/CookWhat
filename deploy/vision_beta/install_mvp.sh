#!/usr/bin/env bash
# Install an already tested CookWhat MVP bundle. Requires root on the Pi.
set -euo pipefail
[[ $EUID == 0 ]]
web_drop=/etc/systemd/system/cookwhat-v1.service.d/98-vision-mvp.conf
proxy_drop=/etc/systemd/system/mainweb.service.d/98-vision-mvp.conf
worker=cookwhat-vision-mvp.service
edge_drop=/etc/systemd/system/cloudflared.service.d/98-cookwhat-photo-privacy.conf
worker_unit="/etc/systemd/system/$worker"
previous=
rollback() {
    echo "Rolling back CookWhat Vision MVP" >&2
    if [[ -n "$previous" ]]; then
        install -m 0644 "$previous/web.conf" "$web_drop"
        install -m 0644 "$previous/worker.service" "$worker_unit"
        systemctl daemon-reload
        systemctl restart "$worker" cookwhat-v1.service
        echo "Previous CookWhat Vision deployment restored" >&2
        return
    fi
    rm -f -- "$web_drop" "$proxy_drop" "$edge_drop"
    systemctl daemon-reload
    systemctl restart cookwhat-v1.service mainweb.service cloudflared.service
    systemctl disable --now "$worker"
    echo "CookWhat Vision MVP rollback complete" >&2
}
if [[ ${1:-} == rollback ]]; then
    if [[ -n ${2:-} ]]; then
        [[ "$2" =~ ^1\.3\.[1-9][0-9]*-[0-9a-f]{7}-[0-9a-f]{12}$ ]]
        previous="/opt/cookwhat/releases/$2/.previous-systemd"
        [[ -s "$previous/web.conf" && -s "$previous/worker.service" ]]
    fi
    rollback
    exit
fi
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
for mapping in ingredient_aliases kitchen_equipment allergen_evidence; do
    file="cookwhat/data/mappings/$mapping.json"
    if [[ ! -s "$bundle/$file" ]] || ! grep -Eq "^[[:xdigit:]]{64}  $file$" "$bundle/SHA256SUMS"; then
        echo "Missing required checksummed mapping: $file" >&2
        exit 1
    fi
done
recipe=/srv/cookwhat/recipes/1.2.1-1756709.sqlite
bundle_digest="$(sha256sum <"$bundle/SHA256SUMS")"
product=1.3.0
model=siglip2-presence-12-v1
infer_timeout=12
upgrade=false
if [[ -f "$bundle/acceptance/complex.json" ]]; then
    product=1.3.1
    model=siglip2-presence-12-v2
    if [[ -f "$bundle/RELEASE_VERSION" ]]; then
        product="$(cat "$bundle/RELEASE_VERSION")"
        grep -Eq '^[[:xdigit:]]{64}  RELEASE_VERSION$' "$bundle/SHA256SUMS"
        case "$product" in
            1.3.2) model=siglip2-presence-12-v3 ;;
            1.3.3) model=siglip2-presence-bulk-v4 ;;
            1.3.4) model=siglip2-presence-bulk-v5 ;;
            1.3.5) model=siglip2-presence-bulk-v6 ;;
            *)
                [[ "$product" =~ ^1\.3\.([6-9]|[1-9][0-9]{1,3})$ ]]
                patch="${product##*.}"
                active_path="$(systemctl show -p WorkingDirectory --value cookwhat-v1.service)"
                if [[ "${active_path##*/}" =~ ^1\.3\.([1-9][0-9]{0,3})- ]]; then
                    (( patch > BASH_REMATCH[1] ))
                fi
                model="siglip2-presence-bulk-v$((patch + 1))"
                ;;
        esac
        infer_timeout=22
    fi
    upgrade=true
    [[ -s "$web_drop" && -s "$proxy_drop" && -s "$edge_drop" && -s "$worker_unit" ]]
    systemctl is-active --quiet "$worker"
    systemctl is-enabled --quiet "$worker"
else
    [[ ! -e "$web_drop" && ! -e "$proxy_drop" && ! -e "$edge_drop" ]]
fi
version="$product-${build:0:7}-${bundle_digest:0:12}"
release="/opt/cookwhat/releases/$version"
proxy="/opt/mainweb/cookwhat-$version"
[[ ! -e "$release" && ! -e "$proxy" ]]
install -d -m 0755 "$release"
cp -a --no-preserve=ownership "$bundle/cookwhat/." "$release/"
if ! $upgrade; then
    install -d -m 0755 "$proxy"
    cp -a --no-preserve=ownership "$bundle/mainweb/." "$proxy/"
    ln -s /opt/mainweb/phase-e-480e451/node_modules "$proxy/node_modules"
    install -o hyatin -g hyatin -m 0600 /opt/mainweb/phase-e-480e451/.env.local "$proxy/.env.local"
    chown -R hyatin:hyatin "$proxy"
fi
chmod 0755 "$release"
chmod -R u=rwX,go=rX "$release"
# Exercise the deployed API lifespan as the service user before changing units.
(
    cd "$release"
    runuser -u cookwhat -- env PYTHONPATH="$release/runtime" COOKWHAT_RECIPE_DB="$recipe" \
        /opt/cookwhat/venv/bin/python - <<'PY'
import asyncio

from backend.app.web.app import app


async def preflight():
    async with app.router.lifespan_context(app):
        print("Packaged CookWhat API startup passed")


asyncio.run(preflight())
PY
)
if $upgrade; then
    previous="$release/.previous-systemd"
    install -d -m 0700 "$previous"
    install -m 0600 "$web_drop" "$previous/web.conf"
    install -m 0600 "$worker_unit" "$previous/worker.service"
fi
trap 'status=$?; if ((status != 0)); then rollback; fi' EXIT
cat >"$worker_unit" <<EOF
[Unit]
Description=CookWhat Vision $product private SigLIP worker
[Service]
User=cookwhat
Group=cookwhat
WorkingDirectory=$release
RuntimeDirectory=cookwhat-vision-mvp
RuntimeDirectoryMode=0700
UMask=0077
Environment=PYTHONPATH=$release/runtime COOKWHAT_VISION_MANIFEST=$release/model/beta-review-policy.json
Environment=HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OPENBLAS_NUM_THREADS=1
Environment=COOKWHAT_INFER_TIMEOUT=$infer_timeout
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
Environment=COOKWHAT_VISION_VERSION=$model
Environment=COOKWHAT_VISION_FEEDBACK=/var/lib/cookwhat/vision-feedback.jsonl
MemorySwapMax=0
LimitCORE=0
EOF
if ! $upgrade; then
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
fi
systemctl daemon-reload
if $upgrade; then
    systemctl restart "$worker" cookwhat-v1.service
else
    systemctl enable --now "$worker"
    systemctl restart cookwhat-v1.service mainweb.service cloudflared.service
fi
/opt/cookwhat/venv/bin/python "$release/check_vision_privacy.py" cloudflared.service mainweb.service cookwhat-v1.service "$worker"
for i in {1..35}; do
    if curl --silent --fail --max-time 2 http://127.0.0.1:8000/cook/api/v1/health >/dev/null &&
       curl --silent --fail --max-time 2 http://127.0.0.1:8000/cook/api/v1/vision/status | grep -q '"available":true'; then
        # Verify the real HTTPS origin before keeping the cutover. No test
        # feedback is submitted to the production log.
        browser="$(mktemp -d /tmp/cookwhat-mvp-acceptance.XXXXXXXX)"
        chown hyatin:hyatin "$browser"
        runuser -u hyatin -- timeout 440 chromium --headless=new --disable-gpu \
            --remote-debugging-port=18301 --user-data-dir="$browser" about:blank >"$browser/chromium.log" 2>&1 &
        browser_pid=$!
        if $upgrade; then
            acceptance=(verify_vision_mvp_browser.mjs "$bundle/acceptance/complex.json")
        else
            acceptance=(verify_vision_mvp_browser.mjs "$bundle/acceptance/tomato.jpg")
        fi
        if timeout 425 node "$bundle/acceptance/${acceptance[0]}" 18301 https://hyatin.com/cook/ \
            "$(dirname "$bundle")/public-browser.json" "${acceptance[1]}" public 2>&1 | tee "$browser/acceptance.log"; then
            kill "$browser_pid" 2>/dev/null || true
        else
            kill "$browser_pid" 2>/dev/null || true
            echo "Public Chromium acceptance failed. Logs: $browser/acceptance.log and $browser/chromium.log" >&2
            exit 1
        fi
        printf 'CookWhat %s passed public Chromium acceptance\n' "$version"
        exit 0
    fi
    sleep 1
done
echo "CookWhat API and Vision readiness timed out before public acceptance" >&2
journalctl -u cookwhat-v1.service -u "$worker" -n 40 --no-pager >&2 || true
exit 1

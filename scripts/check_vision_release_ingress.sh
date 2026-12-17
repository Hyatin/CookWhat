#!/usr/bin/env bash
# Verify a sealed bundle through the same compiled Mainweb ingress in a private loopback stack.
set -euo pipefail
umask 077
export OTEL_PYTHON_LOGGER_PROVIDER=default_logger_provider
bundle="$(realpath "${1:?Pass the sealed release bundle}")"
mainweb="$(realpath "${2:?Pass the active Mainweb application directory}")"
evidence="$(realpath -m "${3:?Pass the private evidence directory}")"
mkdir -p "$evidence"
stack="$(mktemp -d /tmp/cw-release-ingress.XXXXXXXX)"
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    wait 2>/dev/null || true
    rm -rf -- "$stack"
}
trap cleanup EXIT
for port in 18361 18362 18363; do
    if ss -H -ltn "sport = :$port" | grep -q .; then
        echo "Isolated acceptance port is in use: $port" >&2
        exit 1
    fi
done
mkdir "$stack/mainweb"
cp -a --reflink=auto "$mainweb/.next" "$stack/mainweb/.next"
ln -s "$mainweb/node_modules" "$stack/mainweb/node_modules"
origin=http://127.0.0.1:18362
key="$(openssl rand -hex 32)"
base="$bundle/cookwhat"
model="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["modelVersion"])' "$bundle/acceptance/complex.json")"
python=/opt/cookwhat/venv/bin/python
(
    cd "$base"
    export PYTHONPATH="$base/runtime" COOKWHAT_VISION_MANIFEST="$base/model/beta-review-policy.json"
    export COOKWHAT_INFER_TIMEOUT=22 OPENBLAS_NUM_THREADS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
    ulimit -c 0
    exec "$python" -m uvicorn backend.app.vision.jobs:service_from_environment --factory \
        --uds "$stack/vision.sock" --workers 1 --no-access-log
) >"$evidence/worker.log" 2>&1 &
pids+=("$!")
(
    cd "$base"
    export PYTHONPATH="$base/runtime" COOKWHAT_RECIPE_DB=/srv/cookwhat/recipes/1.2.1-1756709.sqlite
    export COOKWHAT_BASE_PATH=/cook COOKWHAT_PUBLIC=1 COOKWHAT_ACCOUNT_ORIGIN="$origin"
    export COOKWHAT_SITE_KEY="$key" COOKWHAT_USER_DB="$stack/users.db"
    export COOKWHAT_VISION_SOCKET="$stack/vision.sock" COOKWHAT_VISION_VERSION="$model"
    export COOKWHAT_VISION_FEEDBACK="$stack/feedback.jsonl"
    ulimit -c 0
    exec "$python" -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 18363 --no-access-log
) >"$evidence/web.log" 2>&1 &
pids+=("$!")
(
    cd "$stack/mainweb"
    export SITE_AUTH_ORIGIN="$origin" COOKWHAT_SITE_KEY="$key"
    export COOKWHAT_VISUAL_PROXY=1 COOKWHAT_UPSTREAM=http://127.0.0.1:18363
    exec node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 18362
) >"$evidence/mainweb.log" 2>&1 &
pids+=("$!")
for i in {1..40}; do
    if curl --noproxy "*" --silent --fail --max-time 2 "$origin/cook/api/v1/vision/status" | grep -q '"available":true'; then
        break
    fi
    sleep 1
done
curl --noproxy "*" --silent --fail --max-time 2 "$origin/cook/api/v1/vision/status" >"$evidence/status.json"
chromium --headless=new --disable-gpu --remote-debugging-port=18361 \
    --user-data-dir="$stack/chromium" about:blank >"$evidence/chromium.log" 2>&1 &
pids+=("$!")
timeout 425 node "$bundle/acceptance/verify_vision_mvp_browser.mjs" 18361 "$origin/cook/" \
    "$evidence/browser.json" "$bundle/acceptance/complex.json" public 2>&1 | tee "$evidence/acceptance.log"
test ! -s "$stack/feedback.jsonl"

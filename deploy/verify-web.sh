#!/usr/bin/env bash
# Read-only smoke against a local candidate. Pass the loopback port.
set -euo pipefail
port=${1:?Supply loopback port}
[[ $port =~ ^[0-9]{1,5}$ ]] || exit 2
base="http://127.0.0.1:$port/cook"
get() { curl --fail --silent --show-error --noproxy '*' --max-time 15 "$@"; }
get "$base/api/v1/health" | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("status") != "ok")'
for path in / /static/hyatin-design-tokens.css /static/app.js /static/illustrations/plate.svg; do
  get "$base$path" >/dev/null
done
get "$base/api/v1/recommendations" -H 'Content-Type: application/json' \
  --data '{"user_ingredients":["tomato","egg"],"limit":1}' |
  python3 -c 'import json,sys; r=json.load(sys.stdin); sys.exit(len(r["can_cook_now"]) != 1 or bool(r["can_cook_now"][0]["missing"]))'

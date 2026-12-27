#!/usr/bin/env bash
# Stage, activate or roll back CookWhat 1.4.3. No Mainweb or user-store changes.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
web=cookwhat-v1.service
worker=cookwhat-vision-mvp.service
old_web=/opt/cookwhat/releases/1.4.2-design-system
old_worker=/opt/cookwhat/releases/1.3.9-752085c-4ee7d2b680bc
new_web=/opt/cookwhat/releases/1.4.3-web
new_worker=/opt/cookwhat/releases/1.4.3-worker
new_db=/srv/cookwhat/recipes/1.4.3.sqlite
web_override=/etc/systemd/system/$web.d/zzzz-1.4.3.conf
worker_override=/etc/systemd/system/$worker.d/zzzz-1.4.3.conf
web_bundle=/home/hyatin/CookWhat-1.4.3-rc2/build/rc2
vision_bundle=/home/hyatin/CookWhat-1.4.3-rc3/build/rc3

die() { printf '%s\n' "$*" >&2; exit 1; }
workdir() { systemctl show "$1" -p WorkingDirectory --value; }
absent() { [[ ! -e $1 && ! -L $1 ]]; }
digest() { printf '%s  %s\n' "$1" "$2" | sha256sum --quiet -c -; }
old_units() { [[ $(workdir "$web") == "$old_web" && $(workdir "$worker") == "$old_worker" ]]; }

status() {
    local endpoint=$1 count=$2
    for ((attempt=0; attempt<count; attempt++)); do
        if curl --noproxy '*' -fsS --max-time 2 "$endpoint/api/v1/health" 2>/dev/null |
            python3 -I -c 'import json,sys;sys.exit(json.load(sys.stdin)["status"]!="ok")' 2>/dev/null &&
            curl --noproxy '*' -fsS --max-time 3 "$endpoint/api/v1/vision/status" 2>/dev/null |
            python3 -I -c 'import json,sys;d=json.load(sys.stdin);sys.exit(not(d["available"] and len(d["supported_ingredients"])==52 and len(d["experimental_ingredients"])==185))' 2>/dev/null; then
            return 0
        fi
        sleep 1
    done
    return 1
}

rollback() {
    local file
    for file in "$web_override" "$worker_override"; do
        if ! absent "$file"; then
            [[ -f $file && ! -L $file && $(stat -c %u "$file") == 0 ]] || return 1
            cmp -s "$file" "$here/$(basename "$(dirname "$file")" .service.d).conf" || return 1
            absent "$file.disabled" || return 1
        fi
    done
    for file in "$web_override" "$worker_override"; do
        if ! absent "$file"; then mv -T -- "$file" "$file.disabled" || return 1; fi
    done
    systemctl daemon-reload && old_units &&
        systemctl restart "$worker" && systemctl restart "$web" && status http://127.0.0.1:8187 90
}

stage() {
    old_units || die 'Current service directories differ from the approved rollback baseline.'
    local target
    for target in "$new_web" "$new_worker" "$new_db" "$web_override" "$worker_override"; do
        absent "$target" || die "Destination already exists: $target"
    done
    digest 59462d81223c8a1c53a5b17fe5bfc553a5576e2e93a9c1da195aca8afde15b44 "$web_bundle/web/SHA256SUMS"
    digest d2adec3add13962c96e6d81921b12925da15bfcd8454f33c365ca855331d3802 "$vision_bundle/SHA256SUMS"
    digest eaae03f50fc8fe088186f15af326cc05c3893f3d88e6e550a0def006fa9f6ff3 "$web_bundle/catalog.sqlite"
    (cd "$web_bundle/web" && sha256sum --quiet -c SHA256SUMS)
    (cd "$vision_bundle" && sha256sum --quiet -c SHA256SUMS)
    [[ $(readlink -f "$vision_bundle/worker/model") == "$old_worker/model" ]]
    umask 022
    install -d -m 0755 "$new_web" "$new_worker"
    cp -R -- "$web_bundle/web/." "$new_web/"
    cp -R -- "$vision_bundle/worker/backend" "$new_worker/"
    chown -R root:root "$new_web" "$new_worker"
    chmod -R a+rX,go-w "$new_web" "$new_worker"
    ln -s "$old_worker/model" "$new_worker/model"
    cp -R -- "$old_web/backend/app/web/static/dishes" "$new_web/backend/app/web/static/dishes"
    install -o root -g cookwhat -m 0440 "$web_bundle/catalog.sqlite" "$new_db"
    digest eaae03f50fc8fe088186f15af326cc05c3893f3d88e6e550a0def006fa9f6ff3 "$new_db"
    local venv_root lock
    for venv_root in "$new_worker" "$new_web"; do
        lock=$here/web-requirements.txt
        [[ $venv_root != "$new_worker" ]] || lock=$here/../vision-rc3/requirements.txt
        python3 -m venv "$venv_root/venv"
        "$venv_root/venv/bin/python" -m pip --isolated install --no-index --disable-pip-version-check --require-hashes --find-links "$vision_bundle/wheels" -r "$lock"
        "$venv_root/venv/bin/python" -m pip --isolated check
    done
    # Preserve the Web bundle manifest and record the official release independently.
    printf '1.4.3\n' >"$new_web/PRODUCT_VERSION"
    printf '1.4.3\n' >"$new_worker/PRODUCT_VERSION"
    runuser -u cookwhat -- test -r "$new_db"
    runuser -u cookwhat -- test -r "$new_worker/model/beta-review-policy.json"
    printf 'Staged 1.4.3. Services retain their previous configuration.\n'
}

activate() {
    old_units || die 'Current service directories differ from the approved rollback baseline.'
    absent "$web_override" && absent "$worker_override" &&
        absent "$web_override.disabled" && absent "$worker_override.disabled" || die 'Release overrides already exist.'
    [[ $(cat "$new_web/PRODUCT_VERSION") == 1.4.3 && $(cat "$new_worker/PRODUCT_VERSION") == 1.4.3 ]]
    digest eaae03f50fc8fe088186f15af326cc05c3893f3d88e6e550a0def006fa9f6ff3 "$new_db"
    runuser -u cookwhat -- test -r "$new_db"
    trap 'trap - ERR; echo "Activation failed. Attempting rollback." >&2; rollback || echo "Rollback requires operator attention." >&2; exit 1' ERR
    install -D -o root -g root -m 0644 "$here/cookwhat-v1.conf" "$web_override"
    install -D -o root -g root -m 0644 "$here/cookwhat-vision-mvp.conf" "$worker_override"
    systemctl daemon-reload
    [[ $(workdir "$web") == "$new_web" && $(workdir "$worker") == "$new_worker" ]]
    systemctl restart "$worker"
    systemctl restart "$web"
    status http://127.0.0.1:8187 90
    curl -fsS --max-time 15 https://hyatin.com/cook/api/v1/health |
        python3 -I -c 'import json,sys;sys.exit(json.load(sys.stdin)["status"]!="ok")'
    trap - ERR
    printf 'CookWhat 1.4.3 active. Recheck login and a real image through the public entry.\n'
}

case "${1:---plan}" in
    --plan) printf '%s\n' "Web: $old_web -> $new_web" "Worker: $old_worker -> $new_worker" "Catalog: $new_db" 'Use --stage, then --activate after signed-off real-account acceptance. Use --rollback to restore both baseline units.' ;;
    --stage|--activate|--rollback)
        [[ $EUID -eq 0 ]] || die 'Requires administrator privileges.'
        exec 9>/run/lock/cookwhat-release-1.4.3.lock
        flock -n 9 || die 'Another release operation is running.'
        case "$1" in --stage) stage ;; --activate) activate ;; --rollback) rollback || die 'Rollback not verified.' ;; esac ;;
    *) die 'Usage: release.sh [--plan|--stage|--activate|--rollback]' ;;
esac

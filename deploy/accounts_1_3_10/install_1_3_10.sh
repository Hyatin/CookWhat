#!/usr/bin/env bash
# Install the CookWhat 1.3.10 account-maintenance release on the Pi.
# Requires root. Idempotence: refuses to overwrite an existing release dir.
#
#   sudo bash deploy/accounts_1_3_10/install_1_3_10.sh [path-to-1.3.10-source]
#   sudo bash deploy/accounts_1_3_10/install_1_3_10.sh --rollback
#
# What it does:
#   1. Snapshots the production user database (daily backup + labelled pre-1.3.10 copy).
#   2. Builds /opt/cookwhat/releases/1.3.10-<sha7>-<digest12> from the running
#      1.3.9 release plus the updated web frontend files (no model/data changes).
#   3. Repoints the cookwhat-v1.service drop-in (saved to .previous-systemd for rollback).
#   4. Restarts cookwhat-v1.service and verifies health + new UI; rolls back on failure.
set -euo pipefail
[[ $EUID == 0 ]]

DROP=/etc/systemd/system/cookwhat-v1.service.d/98-vision-mvp.conf
RELEASE_ROOT=/opt/cookwhat/releases
USER_DB=/var/lib/cookwhat/users.sqlite
BACKUP_TOOL=/opt/cookwhat/current/scripts/user_database.py
default_src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

fail() { echo "ERROR: $*" >&2; exit 1; }

wait_healthy() {
    # The web app loads the recipe catalog on startup (~3 s on the Pi), so
    # poll instead of assuming it is ready right after restart.
    local deadline=$((SECONDS + 30))
    until curl -fsS http://127.0.0.1:8187/api/v1/health >/dev/null 2>&1; do
        (( SECONDS < deadline )) || return 1
        sleep 1
    done
    return 0
}

rollback_to() {
    local release="$1"
    local previous="$release/.previous-systemd/web.conf"
    [[ -s "$previous" ]] || fail "No saved previous drop-in at $previous"
    install -m 0644 "$previous" "$DROP"
    systemctl daemon-reload
    systemctl restart cookwhat-v1.service
    wait_healthy || fail "Rollback health check failed"
    echo "Rolled back cookwhat-v1.service to $(systemctl show -p WorkingDirectory --value cookwhat-v1.service)"
}

if [[ ${1:-} == "--rollback" ]]; then
    current="$(systemctl show -p WorkingDirectory --value cookwhat-v1.service)"
    [[ "$current" == "$RELEASE_ROOT"/1.3.10-* ]] || fail "cookwhat-v1 is not on a 1.3.10 release ($current)"
    rollback_to "$current"
    exit 0
fi

SRC="$(realpath "${1:-$default_src}")"
[[ -f "$SRC/backend/app/web/index.html" && -f "$SRC/backend/app/web/static/account.js" ]] \
    || fail "Source tree not found at $SRC"
grep -q "1.3.10" "$SRC/backend/app/web/static/app.js" \
    || fail "Source tree does not carry the 1.3.10 UI version"

CURRENT="$(systemctl show -p WorkingDirectory --value cookwhat-v1.service)"
[[ "$CURRENT" == "$RELEASE_ROOT"/1.3.9-* || "$CURRENT" == "$RELEASE_ROOT"/1.3.10-* ]] \
    || fail "Unexpected active release: $CURRENT"
[[ -s "$DROP" ]] || fail "Missing drop-in $DROP"
grep -q "$CURRENT" "$DROP" || fail "Drop-in does not reference the active release"

# ---- 1. backup production user database BEFORE any change ----
[[ -r "$USER_DB" ]] || fail "User database not readable: $USER_DB"
daily="$(runuser -u cookwhat -- /opt/cookwhat/venv/bin/python "$BACKUP_TOOL" backup "$USER_DB" /var/lib/cookwhat/backups)"
pre="/var/lib/cookwhat/backups/pre-1.3.10-$(date +%Y%m%d-%H%M%S).sqlite"
cp -a "/var/lib/cookwhat/backups/$daily" "$pre"
chown cookwhat:cookwhat "$pre"
echo "User database backed up: $daily -> $pre"

# ---- 2. assemble the 1.3.10 release ----
CHANGED_FILES=(
    backend/app/web/index.html
    backend/app/web/static/account.js
    backend/app/web/static/app.js
    backend/app/web/static/style.css
)
for f in "${CHANGED_FILES[@]}"; do
    [[ -f "$SRC/$f" ]] || fail "Missing source file $SRC/$f"
done
digest="$(cd "$SRC" && sha256sum "${CHANGED_FILES[@]}" | sha256sum | cut -c1-12)"
build="$(git -C "$SRC" rev-parse --short=7 HEAD 2>/dev/null || echo 0000000)"
[[ "$build" =~ ^[0-9a-f]{7}$ ]] || build=0000000
version="1.3.10-$build-$digest"
release="$RELEASE_ROOT/$version"
reusable=""
for candidate in "$RELEASE_ROOT"/1.3.10-*-"$digest"; do
    [[ -d "$candidate" && -f "$candidate/RELEASE_VERSION" ]] || continue
    [[ "$(cat "$candidate/RELEASE_VERSION")" == "1.3.10" ]] || continue
    ok=1
    for f in "${CHANGED_FILES[@]}"; do
        cmp -s "$candidate/$f" "$SRC/$f" || { ok=0; break; }
    done
    if (( ok )); then reusable="$candidate"; break; fi
done
if [[ -n "$reusable" ]]; then
    release="$reusable"
    echo "Reusing prepared release: $release"
else
    [[ ! -e "$release" ]] || fail "Release already exists with different contents: $release"
    install -d -m 0755 "$release"
    for item in backend check_vision_privacy.py data model runtime; do
        [[ -e "$CURRENT/$item" ]] || fail "Base release missing $item"
        cp -a --no-preserve=ownership "$CURRENT/$item" "$release/"
    done
    for f in "${CHANGED_FILES[@]}"; do
        install -D -m 0644 -o root -g root "$SRC/$f" "$release/$f"
    done
    printf '%s\n' "1.3.10" > "$release/RELEASE_VERSION"
    chmod -R u=rwX,go=rX "$release"
    echo "Release assembled: $release"
fi

# ---- 3. repoint drop-in (saved for rollback) ----
previous="$release/.previous-systemd"
install -d -m 0700 "$previous"
install -m 0600 "$DROP" "$previous/web.conf"

restore_on_error() {
    status=$?
    if ((status != 0)); then
        echo "Install failed (status $status); restoring previous drop-in" >&2
        rollback_to "$release" || true
    fi
}
trap restore_on_error EXIT

sed -i "s#$CURRENT#$release#g" "$DROP"
grep -q "$release" "$DROP" || fail "Drop-in update failed"
systemctl daemon-reload
systemctl restart cookwhat-v1.service

# ---- 4. verify (poll until the app has loaded its catalog) ----
wait_healthy || fail "New release did not become healthy"
curl -fsS http://127.0.0.1:8187/ | grep -q 'id="verify-view"' || fail "New verification UI not served"
trap - EXIT
echo "OK: cookwhat-v1.service running from $release"
echo "Rollback: sudo bash $SRC/deploy/accounts_1_3_10/install_1_3_10.sh --rollback"

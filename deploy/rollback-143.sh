#!/usr/bin/env bash
# Only withdraw the dedicated RC override. Never restore account data over newer writes.
set -euo pipefail
unit=cookwhat-v1.service
base=/opt/cookwhat/releases/1.4.2-design-system
rc=/opt/cookwhat/releases/1.4.3-rc1
override=/etc/systemd/system/$unit.d/zzzz-1.4.3-rc1.conf
saved=$override.disabled
case "${1:---plan}" in
  --plan)
    printf 'Withdraw %s only. Reload systemd, restart %s and verify %s\n' "$override" "$unit" "$base"
    exit 0 ;;
  --apply) ;;
  *) exit 2 ;;
esac
[[ $EUID -eq 0 && -f $override && ! -L $override && ! -e $saved && ! -L $saved ]]
[[ $(stat -c %u "$override") == 0 ]]
grep -Fxq "WorkingDirectory=$rc" "$override"
[[ $(systemctl show -p WorkingDirectory --value "$unit") == "$rc" ]]
[[ -f $base/RELEASE_VERSION && -f /srv/cookwhat/recipes/1.4.0-phase2-frozen.sqlite ]]
grep -Fxq 1.4.2-design-system "$base/RELEASE_VERSION"
mv -n -- "$override" "$saved"
[[ ! -e $override && -f $saved ]]
systemctl daemon-reload
if [[ $(systemctl show -p WorkingDirectory --value "$unit") != "$base" ]]; then
  mv -n -- "$saved" "$override"
  systemctl daemon-reload
  echo 'Unexpected previous unit. No restart performed.' >&2
  exit 1
fi
systemctl restart "$unit"
for attempt in {1..45}; do
  if curl --noproxy '*' -fs --max-time 2 http://127.0.0.1:8187/api/v1/health |
      python3 -I -c 'import json,sys;sys.exit(json.load(sys.stdin).get("status")!="ok")' 2>/dev/null; then
    systemctl is-active --quiet "$unit"
    echo 'Previous Web service healthy. Verify public route, login and Vision separately.'
    exit 0
  fi
  sleep 1
done
echo 'Rollback health failed. Preserve both releases and inspect service logs locally.' >&2
exit 1

#!/usr/bin/env bash
# Remove only the dedicated Worker override. The existing Web socket remains fixed.
set -euo pipefail

unit=cookwhat-vision-mvp.service
previous=/opt/cookwhat/releases/1.3.9-752085c-4ee7d2b680bc
candidate=/opt/cookwhat/releases/1.4.3-rc3-worker
override=/etc/systemd/system/$unit.d/zzzz-1.4.3-rc3.conf
saved=$override.disabled
case "${1:---plan}" in
  --plan)
    printf 'Withdraw %s, restart %s and verify %s\n' "$override" "$unit" "$previous"
    exit 0 ;;
  --apply) ;;
  *) exit 2 ;;
esac
[[ $EUID -eq 0 && -f $override && ! -L $override && ! -e $saved && ! -L $saved ]]
[[ $(stat -c %u "$override") == 0 ]]
[[ -d $previous && $(systemctl show -p WorkingDirectory --value "$unit") == "$candidate" ]]
grep -Fxq "WorkingDirectory=$candidate" "$override"
mv -n -- "$override" "$saved"
[[ ! -e $override && -f $saved ]]
systemctl daemon-reload
if [[ $(systemctl show -p WorkingDirectory --value "$unit") != "$previous" ]]; then
  mv -n -- "$saved" "$override"
  systemctl daemon-reload
  echo 'Unexpected previous Worker configuration. No restart performed.' >&2
  exit 1
fi
systemctl restart "$unit"
for attempt in {1..60}; do
  if curl --noproxy '*' -fs --max-time 2 http://127.0.0.1:8187/api/v1/vision/status |
    python3 -I -c 'import json,sys;r=json.load(sys.stdin);sys.exit(not(r.get("available") and len(r["supported_ingredients"])==52 and len(r["experimental_ingredients"])==185))' 2>/dev/null; then
    systemctl is-active --quiet "$unit"
    echo 'Previous Worker available through Web'
    exit 0
  fi
  sleep 1
done
echo 'Rollback status check failed. Preserve both releases.' >&2
exit 1

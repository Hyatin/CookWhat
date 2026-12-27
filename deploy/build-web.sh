#!/usr/bin/env bash
# Package one committed Web revision. Catalog, photo assets and worker are independent.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=${1:?Supply an unused output directory}
revision=$(git rev-parse --verify "${2:-HEAD}^{commit}")
version=$(git show "$revision:pyproject.toml" | python3 -I -c 'import sys,tomllib; print(tomllib.load(sys.stdin.buffer)["project"]["version"])')
case "$version" in
  1.4.2) label=1.4.2-candidate ;;
  1.4.3) if git cat-file -e "$revision:scripts/build_rc2.py" 2>/dev/null; then label=1.4.3-rc2; else label=1.4.3-rc1; fi ;;
  *) echo 'Unreviewed version' >&2; exit 1 ;;
esac
mkdir -- "$out"
git archive --format=tar "$revision" backend/__init__.py backend/app/{__init__.py,auth,database,domain,recommendation,web} \
  backend/app/vision/{__init__.py,upload.py} data/mappings/{ingredient_aliases,kitchen_equipment,allergen_evidence}.json \
  deploy/web-1.4.2.txt scripts/user_database.py | tar -xf - -C "$out"
cd "$out"
printf '%s-%s\n' "$label" "$revision" > RELEASE_VERSION
find backend data deploy scripts RELEASE_VERSION -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
sha256sum --quiet -c SHA256SUMS

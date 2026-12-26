#!/usr/bin/env bash
# Package one committed Web revision. Catalog, photo assets and worker are independent.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=${1:?Supply an unused output directory}
revision=$(git rev-parse --verify "${2:-HEAD}^{commit}")
mkdir -- "$out"
git archive --format=tar "$revision" backend/__init__.py backend/app/{__init__.py,auth,database,domain,recommendation,web} \
  backend/app/vision/{__init__.py,upload.py} data/mappings/{ingredient_aliases,kitchen_equipment,allergen_evidence}.json \
  deploy/web-1.4.2.txt scripts/user_database.py | tar -xf - -C "$out"
cd "$out"
printf '1.4.2-candidate-%s\n' "$revision" > RELEASE_VERSION
find backend data deploy scripts RELEASE_VERSION -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
sha256sum --quiet -c SHA256SUMS

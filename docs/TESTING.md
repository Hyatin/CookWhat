# Verification

See [RC1 targeted tests and manual identity checks](RELEASE-1.4.3.md) for the 1.4.3 release. The previous benchmark uses the original frozen catalog.

Run from the checkout with Python 3.13, Node.js, Bash and Git. Install the Web lock in an isolated test venv plus pytest, Pillow and NumPy for local image fixtures. Chromium checks use Playwright and /usr/bin/chromium. Run sequentially. Do not export service credentials.

```bash
scripts/check-web.sh
ruff check backend/app/{auth,database,domain,ingestion,recommendation,web} --select F821,F811,F601
mypy --follow-imports=skip --ignore-missing-imports backend/app/web/*.py backend/app/recommendation/*.py
pip-audit --disable-pip --no-deps -r deploy/web-1.4.2.txt
python scripts/check_frozen_catalog.py "$CATALOG"
PYTHONPATH=. python scripts/check_ready.py "$CATALOG"
PYTHONPATH=. python scripts/check_browser.py "$CATALOG"
```

The portable suite checks syntax, APIs, persistence and domain behavior. The frozen checks expect the authorized Phase II SQLite release. The ready check independently compares every ready page for egg and tomato against SQLite and the default profile. The browser check starts its own loopback process and temporary account store, supplies synthetic signed assertions and blocks external page requests. Use ordinary Python with assertions enabled.

For full historical tests provision the authorized archived data/vision fixtures, local offline model cache and research test environment in a private checkout. Preserve the two tracked Vision manifests. Never fetch datasets or retrain to satisfy a missing fixture. Run with the following command and keep skip reasons with the run.

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  nice -n15 python -m pytest -q -rs -p no:cacheprovider
```

The full suite includes historical inference and dataset checks. Do not schedule it alongside release benchmarks. See [audit](AUDIT-1.4.2.md) for what was actually executed and [deployment](DEPLOYMENT.md) for the release smoke test.

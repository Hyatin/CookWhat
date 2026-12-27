"""Start the protected local acceptance stack using the deployed identity bridge build."""
import contextlib
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
RC2 = Path(sys.argv[2]).resolve()
RC3 = Path(sys.argv[3]).resolve()
MAIN = Path(sys.argv[4]).resolve()
OUT = Path(sys.argv[5]).resolve()
ORIGIN = "http://127.0.0.1:18746"
os.umask(0o077)
OUT.mkdir(mode=0o700)
next_dir = OUT / "bridge"
next_dir.mkdir()
shutil.copytree(MAIN / ".next", next_dir / ".next", ignore=shutil.ignore_patterns("cache"))
for name in ("package.json", "next.config.ts", "next.config.mjs", "next.config.js"):
    if (MAIN / name).is_file():
        shutil.copyfile(MAIN / name, next_dir / name)
(next_dir / "node_modules").symlink_to(MAIN / "node_modules")
auth = {}
allowed = {"NEXT_PUBLIC_SUPABASE_URL", "NEXT_PUBLIC_SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY"}
for row in (MAIN / ".env.local").read_text().splitlines():
    key, equals, value = row.partition("=")
    if equals and key in allowed:
        auth[key] = value.strip().strip("'\"")
if set(auth) != allowed or not auth["NEXT_PUBLIC_SUPABASE_URL"].startswith("https://"):
    raise SystemExit("Identity configuration unavailable")
access = OUT / "access-token"
access.write_text(secrets.token_urlsafe(27) + "\n")
key = secrets.token_hex(32)
sock = OUT / "vision.sock"
base = {"PATH":"/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE":"1", "HF_HUB_OFFLINE":"1", "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1"}

with contextlib.ExitStack() as stack:
    def start(name, workdir, command, **env):
        output = stack.enter_context((OUT / (name + ".log")).open("wb"))
        child = subprocess.Popen(command, cwd=workdir, env={**base, **env}, stdout=output, stderr=output)
        def stop():
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=18)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        stack.callback(stop)
        return child

    worker_path = RC3 / "worker"
    worker = start("vision", worker_path, ["/usr/bin/nice","-n","15","/tmp/rc3venv/bin/python","-m","uvicorn","backend.app.vision.jobs:service_from_environment","--factory","--uds",str(sock),"--no-access-log"], COOKWHAT_VISION_MANIFEST=str(worker_path/"model/beta-review-policy.json"), COOKWHAT_INFER_TIMEOUT="22")
    for attempt in range(120):
        if sock.is_socket():
            break
        if worker.poll() is not None:
            raise SystemExit("Worker startup failed")
        time.sleep(0.5)
    else:
        raise SystemExit("Worker startup timed out")
    web = start("web", RC2/"web", ["/usr/bin/nice","-n","12","/tmp/cw142clean/bin/python","-m","uvicorn","backend.app.web.app:app","--host","127.0.0.1","--port","18747","--no-proxy-headers","--no-access-log"], COOKWHAT_RECIPE_DB=str(RC2/"catalog.sqlite"), COOKWHAT_PUBLIC="1", COOKWHAT_BASE_PATH="/cook", COOKWHAT_USER_DB=str(OUT/"users.sqlite"), COOKWHAT_ACCOUNT_ORIGIN=ORIGIN, COOKWHAT_SITE_KEY=key, COOKWHAT_VISION_SOCKET=str(sock), COOKWHAT_VISION_VERSION="siglip2-presence-bulk-v10")
    bridge = start("bridge", next_dir, ["/usr/bin/nice","-n","12","/usr/bin/node",str(MAIN/"node_modules/next/dist/bin/next"),"start","--hostname","127.0.0.1","--port","18748"], **auth, SITE_AUTH_ALLOW_SIGNUP="0", SITE_AUTH_ORIGIN=ORIGIN, COOKWHAT_UPSTREAM="http://127.0.0.1:18747", COOKWHAT_SITE_KEY=key, SITE_AUTH_DATA_DIR=str(OUT/"identity"), COOKWHAT_VISUAL_PROXY="1", NEXT_TELEMETRY_DISABLED="1")
    gate = start("gate", OUT, ["/usr/bin/node", str(ROOT/"private-gate.mjs"), str(access), "18746", "18748"])
    def stop_signal(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop_signal)
    while all(p.poll() is None for p in (worker, web, bridge, gate)):
        time.sleep(1)
    raise SystemExit("An isolated component stopped")

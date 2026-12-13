"""Persistent dependency runner. Workers publish an atomic result and hold a per-job lock."""
import argparse
from datetime import datetime, timezone
import fcntl
from itertools import count
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

STATE = Path("data/staging/vision-100/supervisor")
INTERVAL = 20


def save(path, data):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def load(path):
    return json.loads(path.read_text()) if path.exists() else {}


def lock(path):
    file = path.open("a")
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        return None
    return file


def worker(name):
    from scripts.vision_supervisor_jobs import WindowsUnavailable, execute
    with lock(STATE / f"{name}.lock") or open(os.devnull) as guard:
        if guard.name == os.devnull:
            return
        result = STATE / f"{name}.result.json"
        if load(result).get("code") == 0:
            return
        heartbeat = STATE / f"{name}.heartbeat.json"
        def report(**fields):
            save(heartbeat, {"time": time.time(), **fields})
        try:
            report(phase="starting")
            code, details = execute(name, report)
        except WindowsUnavailable as error:
            code, details = 2, {"reason":str(error),"phase":"waiting_windows_reconnect"}
        except Exception as error:
            traceback.print_exc()
            code, details = 1, {"error": str(error)}
        save(result, {"code": code, "details": details, "time": time.time()})


def graph(state):
    jobs = {"adopt": (), "coverage": ("adopt",), "calibrate": ("adopt",),
            "student02-private": ("adopt",), "acquisition": ("coverage",),
            "presence-acquisition": ("coverage",), "presence-tail": ("presence-acquisition",),
            "presence-alias": ("presence-tail",),
            "presence-repair-tail": ("presence-alias",),
            "teacher-004": ("coverage", "calibrate")}
    jobs["training-input"] = ("calibrate",)
    jobs["absence-scale"] = ("calibrate",)
    jobs["background-scale"] = ("absence-scale",)
    jobs["calibrated-scale"] = ("background-scale",)
    jobs["loss-repair-cycle"] = ("student-62be2e7fc2eba101",)
    for path in sorted((STATE/"approved-training").glob("*.json")):
        if len(path.stem)==16 and all(c in "0123456789abcdef" for c in path.stem):
            jobs[f"student-{path.stem}"] = ("calibrate",)
    # Grow a bounded wave as soon as the preceding wave has been reconciled.
    for index in count(5):
        prior=f"teacher-{index-1:03}"
        if state.get(prior, {}).get("status") != "complete":
            break
        jobs[f"teacher-{index:03}"] = (prior,)
    return jobs


def supervise():
    global_lock = lock(STATE / "supervisor.lock")
    if global_lock is None:
        raise SystemExit("Supervisor already active")
    state_path = STATE / "state.json"
    known = load(state_path).get("jobs", {})
    for entry in known.values():
        if entry.get("status") in {"dispatching", "running", "stalled"}:
            entry["status"] = "resume_pending"
    while True:
        now = time.time()
        jobs = graph(known)
        for name, dependencies in jobs.items():
            entry = known.setdefault(name, {"attempts": 0})
            result_path = STATE / f"{name}.result.json"
            result = load(result_path)
            beat = load(STATE / f"{name}.heartbeat.json")
            guard = lock(STATE / f"{name}.lock")
            if guard is None:
                entry.update(status="stalled" if (beat.get("phase")=="stalled" or now-beat.get("time",now)>1800) else "running", heartbeat=beat)
                continue
            guard.close()
            if result.get("code") == 0:
                entry.update(status="complete", result=result)
                continue
            if result.get("code") == 3:
                entry.update(status="blocked", result=result)
                continue
            if (STATE / "maintenance-mode").exists() and (
                name.startswith(("teacher-", "student-", "presence-"))
                or name in {"acquisition", "training-input", "absence-scale", "background-scale",
                            "calibrated-scale", "loss-repair-cycle"}
            ) and entry.get("status") not in {"resume_pending", "running", "stalled"}:
                entry.update(status="maintenance_paused")
                continue
            if any(known.get(d, {}).get("status") != "complete" for d in dependencies):
                entry.update(status="dependency_wait", dependencies=dependencies)
                continue
            if not result and entry.get("status") in {"dispatching", "running", "stalled"}:
                if now-entry.get("dispatched",now)<45:
                    continue
                result={"code":1,"details":{"error":"Worker exited without a durable result"},"time":now}
                save(result_path,result)
            if result:
                entry["result"] = result
                if result["code"] == 2:
                    entry["attempts"] = 0
                elif entry["attempts"] >= 5:
                    entry["status"] = "blocked"
                    continue
                delay = min(3600, 60 * 2 ** entry["attempts"]) if result["code"] != 2 else 300
                if name == "loss-repair-cycle" and result["code"] == 2:
                    child = result["details"].get("job")
                    if child and (load(STATE / f"{child}.result.json").get("code") in {0, 3}
                                  or known.get(child, {}).get("status") == "blocked"):
                        delay = 0
                if now-result["time"] < delay:
                    entry["status"] = "waiting_inputs" if result["code"] == 2 else "retry_backoff"
                    continue
                result_path.unlink()
            with (STATE / f"{name}.log").open("a") as log:
                subprocess.Popen([sys.executable, "-u", "-m", "scripts.vision_supervisor", "--worker", name],
                                 stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            entry.update(status="dispatching", attempts=entry["attempts"]+1, dispatched=now)
        save(state_path, {"updated_utc": datetime.now(timezone.utc).isoformat(), "pid":os.getpid(), "jobs":known})
        for _ in range(INTERVAL):
            while True:
                try:
                    if os.waitpid(-1, os.WNOHANG)[0] == 0:
                        break
                except ChildProcessError:
                    break
            time.sleep(1)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker")
    args=parser.parse_args()
    STATE.mkdir(parents=True,exist_ok=True)
    if args.worker:
        worker(args.worker)
    else:
        supervise()

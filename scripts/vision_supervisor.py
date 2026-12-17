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


def pi_storage_block():
    volume = os.statvfs(STATE)
    available = volume.f_bavail * volume.f_frsize
    if available < 20 * 1024**3:
        return f"Pi research volume has {available / 1024**3:.1f} GiB free; 20 GiB required"
    if volume.f_files and volume.f_favail * 20 < volume.f_files:
        return "Pi research volume has less than 5% of its inodes available"
    return None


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
            storage_block = pi_storage_block()
            if storage_block:
                code, details = 2, {"reason": storage_block, "phase": "waiting_pi_storage"}
            else:
                code, details = execute(name, report)
        except WindowsUnavailable as error:
            code, details = 2, {"reason":str(error),"phase":"waiting_windows_reconnect"}
        except Exception as error:
            traceback.print_exc()
            code, details = 1, {"error": str(error)}
        save(result, {"code": code, "details": details, "time": time.time()})


def graph(state, agile=None):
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
    agile = agile or {}
    if agile.get("enabled"):
        jobs["agile-coverage"] = ("adopt",)
        jobs["agile-presence"] = ("agile-coverage",)
        jobs["agile-coverage-refresh"] = ("agile-presence",)
        if agile.get("wide_catalog"):
            jobs["agile-wide-presence"] = ("agile-presence",)
            jobs["agile-wide-coverage"] = ("agile-wide-presence",)
        previous = "agile-coverage"
        if agile.get("bulk"):
            jobs["siglip-bulk-prepare"] = ("agile-coverage",)
            jobs["siglip-bulk-tail"] = ("siglip-bulk-prepare",)
            jobs["siglip-bulk-fit"] = ("siglip-bulk-prepare",)
            jobs["siglip-bulk-evaluate"] = ("siglip-bulk-fit",)
            jobs["siglip-bulk-prepare-02"] = ("siglip-bulk-prepare",)
            jobs["siglip-bulk-fit-02"] = ("siglip-bulk-evaluate", "siglip-bulk-prepare-02")
            jobs["siglip-bulk-evaluate-02"] = ("siglip-bulk-fit-02",)
            if agile.get("extended_holdout"):
                jobs["siglip-holdout-prepare"] = ("siglip-bulk-fit-02",)
                jobs["siglip-holdout-grocery"] = ("siglip-holdout-prepare",)
                jobs["siglip-holdout-evaluate"] = ("siglip-holdout-grocery", "siglip-bulk-fit-02")
                if agile.get("supplemental_holdout"):
                    jobs["siglip-holdout-evaluate-plus"] = ("siglip-holdout-evaluate",)
                jobs["siglip-delta-source"] = ("siglip-bulk-fit-02",)
                jobs["siglip-delta-prepare"] = ("siglip-delta-source", "siglip-holdout-grocery")
                jobs["siglip-delta-fit"] = ("siglip-delta-prepare",)
                jobs["siglip-delta-evaluate"] = ("siglip-delta-fit", "siglip-holdout-evaluate")
                if agile.get("followup_holdout"):
                    jobs["siglip-followup-collect"] = ("siglip-holdout-evaluate-plus", "siglip-delta-fit")
                    jobs["siglip-followup-evaluate-02"] = ("siglip-followup-collect",)
                    jobs["siglip-followup-evaluate-03"] = ("siglip-followup-evaluate-02",)
                    jobs["siglip-followup-coverage"] = ("siglip-followup-evaluate-03",)
                    jobs["siglip-followup-acquire-compact"] = ("siglip-delta-fit",)
                    jobs["siglip-followup-prepare-04"] = ("teacher-090", "siglip-followup-coverage")
                    jobs["siglip-followup-fit-04"] = ("siglip-followup-prepare-04",)
                    jobs["siglip-followup-evaluate-04"] = ("siglip-followup-fit-04",)
                    if agile.get("continuous"):
                        jobs.update(cycle_graph(state))
        for batch in agile["batches"]:
            name = f"siglip-expansion-{batch}"
            jobs[name] = (previous,)
            previous = name
            if agile.get("validate_openimages"):
                jobs[f"siglip-validation-{batch}"] = ("agile-coverage",)
        if agile.get("refresh_after_waves") and not agile.get("bulk"):
            jobs["agile-cohort-refresh"] = tuple(f"teacher-{index:03}" for index in agile["teacher_waves"])
            jobs["siglip-expansion-03"] = (previous, "agile-cohort-refresh")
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


def cycle_graph(state):
    """Keep one open stage per lane, with immutable receipts between lanes."""
    jobs = {}
    open_lanes = set()
    for generation in count(1):
        prefix = f"siglip-cycle-{generation:03d}"
        prior = f"siglip-cycle-{generation - 1:03d}"
        previous_acquire = f"{prior}-acquire"
        previous_recheck = f"{prior}-recheck"
        delivery_can_advance = (state.get(previous_acquire, {}).get("status") != "complete"
                                and state.get(previous_recheck, {}).get("status") == "complete")
        plan_input = previous_recheck if delivery_can_advance else previous_acquire
        lanes = {
            "plan": (plan_input,) if generation > 1 else (),
            "acquire": (f"{prefix}-plan",),
            "holdout": (f"{prefix}-plan",),
            "teacher": (f"{prefix}-plan",),
            "prepare": (f"{prefix}-teacher",),
            "fit": (f"{prefix}-prepare",),
            "recheck": (f"{prefix}-holdout",),
            "evaluate": (f"{prefix}-fit",),
            "package": (f"{prefix}-evaluate", f"{prefix}-recheck"),
        }
        for lane, dependencies in lanes.items():
            name = f"{prefix}-{lane}"
            if lane in open_lanes:
                # A pending fit must be reconciled before preparing another cohort.
                continue
            if lane == "prepare" and generation > 1:
                dependencies += (f"{prior}-fit",)
            jobs[name] = dependencies
            if state.get(name, {}).get("status") != "complete":
                open_lanes.add(lane)
        if len(open_lanes) == len(lanes):
            return jobs


def monitor_delivery(state, now, storage_block):
    """React to a product-output stall, without discarding in-flight checkpoints."""
    path = STATE / "delivery-watchdog.json"
    previous = load(path)
    fit_times = []
    first_ready = {}
    for name, entry in state.items():
        result = entry.get("result", {})
        if not name.startswith("siglip-cycle-") or entry.get("status") != "complete" or not result:
            continue
        detail = result.get("details", {})
        if name.endswith("-fit") and detail.get("fitted_classes"):
            fit_times.append(result["time"])
        elif name.endswith("-package") and detail.get("newly_release_ready"):
            labels = set(detail.get("added_standard", detail.get("added", []))) | set(detail.get("added_experimental", []))
            for label in labels:
                first_ready[label] = min(first_ready.get(label, result["time"]), result["time"])
    progress = max([*fit_times, *first_ready.values()], default=previous.get("started", now))
    if now - max(progress, previous.get("checked", 0)) < 1800:
        if not previous:
            save(path, {"started": now, "last_progress": progress, "strategy": 0})
        return
    active = {name: dict(status=entry["status"], reason=entry.get("result", {}).get("details", {}),
                         heartbeat=entry.get("heartbeat", {}).get("phase"))
              for name, entry in state.items() if name.startswith("siglip-cycle-")
              and entry.get("status") not in {"complete", "dependency_wait"}}
    restarted = []
    if not storage_block:
        for name, metadata in active.items():
            entry = state[name]
            result = entry.get("result", {})
            message = metadata["reason"].get("error", "").casefold()
            transient = ("timed out", "windows ssh", "without a durable result", "connection reset")
            if metadata["status"] == "blocked" and result.get("code") == 1 and any(x in message for x in transient):
                if entry.get("watchdog_retry_result") == result["time"]:
                    continue
                entry.update(attempts=0, watchdog_retry_result=result["time"])
                restarted.append(name)
    save(path, {"started": previous.get("started", now), "checked": now,
                "last_progress": progress, "strategy": previous.get("strategy", 0) + int(not storage_block),
                "storage_block": storage_block, "active": active, "retry_rearmed": restarted})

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
        agile = load(STATE / "agile-expansion.json")
        jobs = graph(known, agile)
        storage_block = pi_storage_block()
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
            allow_teacher = (agile.get("enabled") and name.startswith("teacher-")
                             and int(name.split("-")[1]) in agile["teacher_waves"])
            if (STATE / "maintenance-mode").exists() and not allow_teacher and (
                name.startswith(("teacher-", "student-", "presence-"))
                or name in {"acquisition", "training-input", "absence-scale", "background-scale",
                            "calibrated-scale", "loss-repair-cycle"}
            ) and entry.get("status") not in {"resume_pending", "running", "stalled"}:
                entry.update(status="maintenance_paused")
                continue
            if dependencies and "dependencies_ready" not in entry:
                predecessors = [known.get(d, {}).get("result", {}) for d in dependencies]
                if all(p.get("code") == 0 for p in predecessors):
                    entry["dependencies_ready"] = max(p["time"] for p in predecessors)
            if any(known.get(d, {}).get("status") != "complete" for d in dependencies):
                entry.update(status="dependency_wait", dependencies=dependencies)
                continue
            if not result and entry.get("status") in {"dispatching", "running", "stalled"}:
                if now-entry.get("dispatched",now)<45:
                    continue
                result={"code":1,"details":{"error":"Worker exited without a durable result"},"time":now}
                save(result_path,result)
            if storage_block:
                entry.update(status="waiting_pi_storage", storage_reason=storage_block)
                continue
            entry.pop("storage_reason", None)
            if result:
                entry["result"] = result
                if result["code"] == 2:
                    entry["attempts"] = 0
                elif entry["attempts"] >= 5:
                    entry["status"] = "blocked"
                    continue
                delay = min(3600, 60 * 2 ** entry["attempts"]) if result["code"] != 2 else 300
                if (name.startswith("siglip-expansion-") and result["code"] == 2
                        and result["details"].get("reason") == "Awaiting the preceding batch's persisted full-photo evaluation"
                        and dependencies):
                    delay = 0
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
        if agile.get("continuous"):
            monitor_delivery(known, now, storage_block)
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

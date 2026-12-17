"""CookWhat-specific, private-only supervisor jobs."""
import base64
import fcntl
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

from scripts.fuse_vision100_deficit_teachers import fuse
from scripts.report_vision100_coverage import rows

P = Path("data/staging/vision-100")
B = P / "beta-production"
S = P / "supervisor"
TARGETS = Path("data/vision/hybrid/vision300-targets-v1.json")
REEVAL = Path("data/staging/vision-reevaluation")
WINDOWS = "/home/jiang_weiyan/CookWhatHybrid-1.3-e195801/reevaluation/vision100"
SSH = ["ssh", "-F", "/dev/null", "-i", str(Path.home()/".ssh/cookwhat_windows"),
       "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-l", "Jiang Weiyan", "100.117.53.26"]
WSL = "wsl.exe -d Ubuntu-24.04"
MODEL_ENV = {"PYTHONPATH": f"{Path.cwd()}/{P}/pi-detector-deps:{Path.cwd()}",
             "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
TEACHER_SOURCES = ("oi-presence-repair-tail","oi-presence-alias","oi-presence-tail",
                   "oi-presence-next","oi-presence","grocery-beta","deficits-supervised",
                   "deficits-beta-expanded","deficits-v1","commons-v2","oi-presence-agile01",
                   "oi-presence-agile-wide01","deficits-bulk-tail01","deficits-bulk-tail03")


def python(module, *args, **kwargs):
    return subprocess.run([sys.executable, "-u", "-m", module, *map(str,args)], check=True, **kwargs)


class WindowsUnavailable(RuntimeError):
    pass


def ssh(command, **kwargs):
    try:
        return subprocess.run([*SSH, command], check=True, timeout=kwargs.pop("timeout", 40), **kwargs)
    except subprocess.CalledProcessError as error:
        if error.returncode == 255:
            raise WindowsUnavailable("Windows SSH unavailable; retaining remote checkpoint") from error
        raise
    except subprocess.TimeoutExpired as error:
        raise WindowsUnavailable("Windows request timed out; retaining remote checkpoint") from error


def wsl(script, **kwargs):
    try:
        return ssh(f"{WSL} -- bash -s", input=script, text=True, **kwargs)
    except UnicodeDecodeError as error:
        raise WindowsUnavailable("WSL returned non-UTF-8 transport output; retaining remote checkpoint") from error


def powershell(script, *, timeout=40):
    # Send the script over stdin so task registration cannot hit cmd.exe's command limit.
    payload = base64.b64encode(script.encode("utf-8")).decode()
    loader = ("$source=[Console]::In.ReadLine(); "
              "& ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString("
              "[Convert]::FromBase64String($source))))")
    encoded = base64.b64encode(loader.encode("utf-16le")).decode()
    try:
        result = ssh(f"powershell.exe -NoProfile -NonInteractive -EncodedCommand {encoded}",
                     input=payload + "\n", capture_output=True, text=True, errors="replace",
                     timeout=timeout)
    except subprocess.CalledProcessError as error:
        raise RuntimeError(error.stderr.strip() or error.stdout.strip() or
                           f"Windows PowerShell exited {error.returncode}") from None
    return result.stdout.strip()


def require_windows_storage():
    """Defer GPU dispatch before it can stage data onto a low-space host."""
    volumes = json.loads(powershell(r"""
$ErrorActionPreference = 'Stop'
$distro = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss\*' |
    Where-Object DistributionName -eq 'Ubuntu-24.04'
if (!$distro) { throw 'Ubuntu-24.04 storage location is unavailable' }
$wslDrive = [regex]::Match($distro.BasePath, '[a-zA-Z]:').Value
if (!$wslDrive) { throw 'WSL storage path has no local volume' }
$letters = @($env:SystemDrive, $wslDrive) | Select-Object -Unique
$volumes = @($letters | ForEach-Object {
    $drive = [IO.DriveInfo]::new($_)
    @{drive=$drive.Name; free=$drive.AvailableFreeSpace}
})
ConvertTo-Json -InputObject $volumes -Compress
"""))
    for volume in volumes:
        if volume["free"] < 50 * 1024**3:
            gib = volume["free"] / 1024**3
            raise WindowsUnavailable(f"Windows {volume['drive']} has {gib:.1f} GiB free; 50 GiB required for GPU dispatch")


def task_state(name):
    result=powershell(f"$t=Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue;"
          "if ($t) {$i=$t | Get-ScheduledTaskInfo; [PSCustomObject]@{State=$t.State.ToString();"
          "Result=$i.LastTaskResult}|ConvertTo-Json -Compress} else {'{}'}")
    return json.loads(result)


def schedule(name, runner):
    from scripts.vision_windows_background import BACKGROUND_POWERSHELL

    require_windows_storage()
    powershell(BACKGROUND_POWERSHELL + rf"""
    $ErrorActionPreference='Stop';
    Install-CookWhatTaskHost;
    $a=New-CookWhatHiddenAction 'C:\Windows\System32\wsl.exe' '-d Ubuntu-24.04 -- bash {runner}' '';
    $owner=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name;
    $triggers=@((New-ScheduledTaskTrigger -AtStartup),(New-ScheduledTaskTrigger -AtLogOn -User $owner));
    $s=New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 12);
    Register-ScheduledTask -TaskName '{name}' -Action $a -Trigger $triggers -Settings $s -User $owner -RunLevel Limited -Force | Out-Null;
    Start-ScheduledTask -TaskName '{name}'
    """)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def pull(remote, local):
    partial=local.with_suffix(".part")
    with partial.open("wb") as stream:
        ssh(f"{WSL} -- cat {remote}", stdout=stream, timeout=180)
    expected=ssh(f"{WSL} -- sha256sum {remote}",capture_output=True,text=True).stdout.split()[0]
    if digest(partial)!=expected:
        raise ValueError(f"Transfer hash mismatch: {local}")
    partial.replace(local)
    return expected


def adopt(report):
    checks=[P/"teacher-wave-003/evidence.final.sha256",B/"student02.sha256"]
    subprocess.run(["sha256sum","-c",*map(str,checks)],check=True)
    jobs={"teacher003":"CookWhat-Vision300-Teachers-Wave003",
          "student02":"CookWhat-Vision300-Beta-VerifiedAbsence"}
    status={key:task_state(task) for key,task in jobs.items()}
    codes=wsl(f"cd {WINDOWS}\ncat teacher-wave-003/exit-code beta-fixture-v1/results/exit-code-absence\n",
              capture_output=True).stdout.split()
    if codes != ["0","0"]:
        raise ValueError(f"Unexpected historical exits: {codes}")
    verify={"wave003":json.loads((P/"teacher-wave-003/evidence.final.summary.json").read_text()),
            "student02":json.loads((B/"metrics.json").read_text())["dfine-beta-absence-v1"],"scheduler":status}
    hashes={}
    for remote,local in [
        ("teacher-wave-003/dino.jsonl",P/"teacher-wave-003/dino.jsonl"),
        ("teacher-wave-003/internvl.jsonl",P/"teacher-wave-003/internvl.jsonl"),
        ("beta-fixture-v1/results/dfine-beta-absence-v1/model/model.safetensors",
         B/"results/dfine-beta-absence-v1/model/model.safetensors")]:
        expected=ssh(f"{WSL} -- sha256sum {WINDOWS}/{remote}",capture_output=True,text=True).stdout.split()[0]
        if digest(local)!=expected:
            pull(f"{WINDOWS}/{remote}",local)
        hashes[str(local)]=expected
    return 0,{**verify,"remote_sha256":hashes}


def coverage(report):
    destination=S/"coverage.json"
    rules="data/vision/hybrid/vision300-source-profiles-v1.json"
    temporary=destination.with_suffix(".part")
    with temporary.open("w") as stream:
        python("scripts.report_vision100_coverage",TARGETS,P,"data/staging/hybrid-scale",REEVAL,
               "--profiles",rules,stdout=stream)
    temporary.replace(destination)
    data=json.loads(destination.read_text())
    return 0,{k:data[k] for k in ("target_count","unique_candidate_ingredient_images","classes_with_any_source_proposal")}


def acquisition(report):
    coverage(report)
    previous=P/"deficits-beta-expanded/assets.jsonl"
    import fcntl
    with (P/"deficits-beta-expanded.lock").open("a") as guard:
        try:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            report(phase="waiting_for_existing_acquisition", assets=sum(1 for _ in rows(previous)))
            return 2,{"existing_acquisition_active":True}
    from scripts.acquire_vision100_deficits import freeze
    data=json.loads((S/"coverage.json").read_text())
    profiles=Path("data/vision/hybrid/vision300-source-profiles-v1.json")
    pending=freeze(data,json.loads(profiles.read_text()),200)
    if not pending:
        return 2, {"reason":"No open 200-image class quota gaps"}
    output=P/"deficits-supervised"
    output.mkdir(exist_ok=True)
    index=output/"deficit-roster.json"
    cutoff=S/"acquisition-next.json"
    previous_run=json.loads(cutoff.read_text()) if cutoff.exists() else {}
    if previous_run.get("rotated") and time.time()<previous_run["time"]:
        return 2, {"reason":"Next public acquisition run is in rate backoff"}
    if index.exists() and previous_run:
        archive=output/f"deficit-roster-completed-{int(previous_run['time'])}.json"
        index.replace(archive)
        cutoff.unlink()
    if not index.exists():
        searched={entry["id"] for archive in output.glob("deficit-roster-completed-*.json")
                  for entry in json.loads(archive.read_text())}
        cohort=[entry for entry in pending if entry["id"] not in searched][:20]
        if not cohort:
            return 2, {"reason":"Existing discovery profiles exhausted; awaiting additional sources"}
        temporary=index.with_suffix(".tmp")
        temporary.write_text(json.dumps(cohort,ensure_ascii=False,indent=2))
        temporary.replace(index)
    exclusions=[P/name/"assets.jsonl" for name in
                ("deficits-beta-expanded","deficits-v1","commons-v2","commons","grocery","grocery-beta","openimages-v2","openimages-v3")]
    exclusions=[path for path in exclusions if path.exists()]
    args=[sys.executable,"-u","-m","scripts.acquire_vision100_deficits",str(S/"coverage.json"),
          str(profiles),str(output),"--pages","3","--workers","1"]
    for path in exclusions:
        args.extend(("--exclude",str(path)))
    env={**__import__("os").environ,"CWV_COMMONS_PACING_FILE":str((P/"commons-pacing.state").resolve())}
    with subprocess.Popen(args,env=env) as process:
        started=time.monotonic()
        while process.poll() is None:
            report(phase="acquiring",images=sum(1 for _ in rows(output/"assets.jsonl")),pid=process.pid)
            if time.monotonic()-started>8*3600:
                process.terminate()
                raise TimeoutError("Acquisition session time budget exhausted")
            time.sleep(20)
        if process.returncode:
            raise RuntimeError(f"Acquisition failed: {process.returncode}")
    cutoff.write_text(json.dumps({"time":time.time()+6*3600,"rotated":True}))
    return 2,{"new_source_manifest":str(output/"assets.jsonl"),"open_class_quotas":len(pending)}


def presence_acquisition(report, tail=False, aliases=False, repair_tail=False, agile=False, metadata=None):
    """Adopt or resume the licensed presence download without a duplicate worker."""
    import fcntl
    destination=P/("oi-presence-agile-wide01" if metadata else "oi-presence-agile01" if agile
                  else "oi-presence-repair-tail" if repair_tail else "oi-presence-alias" if aliases
                  else "oi-presence-tail" if tail else "oi-presence-next")
    assets=destination/"assets.jsonl"
    with (P/(destination.name+".lock")).open("a") as guard:
        try:
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return 2, {"existing_acquisition_active":True,"saved":sum(1 for _ in rows(assets))}
        cfg=[P/"oi-v7-class-descriptions.csv",B/"oidv7-human-labels.csv"]
        if not all(path.exists() for path in cfg):
            return 2, {"reason":"Waiting for official Open Images metadata"}
        legacy=Path("data/staging/hybrid-scale")
        argv=[sys.executable,"-u","-m","scripts.acquire_vision300_openimages_presence",
              str(TARGETS),*map(str,cfg),str(metadata or legacy/"sources/oid-train-images.csv"),
              str(destination),"--coverage",str(S/"coverage.json")]
        for source in (legacy/"openimages/assets.jsonl",P/"openimages-v2/assets.jsonl",P/"openimages-v3/assets.jsonl",P/"oi-presence/assets.jsonl",P/"oi-presence/selection.jsonl"):
            argv.extend(("--exclude",str(source)))
        if tail:
            for file in ("assets.jsonl","selection.jsonl"):
                argv.extend(("--exclude",str(P/"oi-presence-next"/file)))
        if aliases:
            argv.extend(("--inventory",str(REEVAL/"capability-inventory.jsonl")))
            for file in ("assets.jsonl","selection.jsonl"):
                argv.extend(("--exclude",str(P/"oi-presence-tail"/file)))
        if repair_tail:
            argv.extend(("--per-class","16" if agile else "40"))
            for file in ("assets.jsonl","selection.jsonl"):
                argv.extend(("--exclude",str(P/"oi-presence-alias"/file)))
                if agile:
                    argv.extend(("--exclude",str(P/"oi-presence-repair-tail"/file)))
                    previous=P/"oi-presence-agile01"/file
                    if metadata and previous.exists():
                        argv.extend(("--exclude",str(previous)))
        with subprocess.Popen(argv) as process:
            while process.poll() is None:
                report(phase="downloading_presence",saved=sum(1 for _ in rows(assets)))
                time.sleep(20)
            if process.returncode:
                raise RuntimeError(f"Presence acquisition failed: {process.returncode}")
    return 0,{"saved":sum(1 for _ in rows(assets)),"manifest":str(assets)}


def wide_presence(report):
    root = Path("data/staging/vision-300-agile")
    final = root / "openimages-train-all.csv"
    if not final.exists():
        partial = final.with_suffix(".part")
        command = ["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "2",
                   "--continue-at", "-", "--limit-rate", "5M", "--max-time", "1800", "--output", str(partial),
                   "https://storage.googleapis.com/openimages/v6/oidv6-train-images-with-labels-with-rotation.csv"]
        with subprocess.Popen(command) as process:
            while process.poll() is None:
                report(phase="downloading_official_full_catalog", bytes=partial.stat().st_size if partial.exists() else 0)
                time.sleep(20)
            if process.returncode:
                return 2, {"reason": "Official full catalog transfer paused; partial retained"}
        partial.replace(final)
    return presence_acquisition(report, tail=True, aliases=True, repair_tail=True, agile=True, metadata=final)


def calibration(report):
    audit=list(rows(P/"beta-fixture-v1/review-audit.jsonl"))
    raw={x["image_id"]:x for x in rows(P/"wave001-review/returned.jsonl")}
    if len(audit)!=len(raw) or any(row["sha256"]!=raw[row["image_id"]]["sha256"] for row in audit):
        raise ValueError("Existing calibration provenance does not match the returned reviews")
    prior=json.loads((P/"beta-fixture-v1/summary.json").read_text())
    return 0,{"existing_training_fixture":str(P/"beta-fixture-v1/manifest.json"),
              "existing_train_boxes":prior["boxes"]["train"],
              "wave003_new_training_boxes":0,
              "reason":"Wave 003 is a new Commons source, with no matching source/class calibration."}


def watch(name, remote, logs, report, exit_file="exit-code", pattern="benchmark.py"):
    last=None
    changed=time.monotonic()
    for _ in range(1600):
        status=task_state(name)
        quoted=" ".join(shlex.quote(x) for x in logs)
        output=wsl(f"""cd {remote} || exit 1
        if test -f {exit_file}; then printf 'EXIT='; cat {exit_file}; fi
        if flock -n ../../bench.lock true; then echo LOCK=free; else echo LOCK=busy; fi
        ps -eo pid,stat,comm,args | awk '$3 ~ /^python/ {{print}}' | grep -F -- {shlex.quote(pattern)} |
          while read -r pid rest; do
            test "$(readlink "/proc/$pid/cwd")" != "$PWD" || printf '%s %s\n' "$pid" "$rest"
          done
        nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader 2>/dev/null | sed 's/^/GPU=/' || true
        for f in {quoted}; do if test -f "$f"; then stat -c '%n %s %Y' "$f"; fi; done
        """,capture_output=True).stdout.splitlines()
        for line in output:
            if line.startswith("EXIT="):
                if line!="EXIT=0":
                    raise RuntimeError(f"{name} exited with {line}")
                return {"scheduler":status,"persisted":output}
        signature=tuple(line for line in output if not line.startswith(("LOCK=","GPU=")))
        own_process=any(pattern in line for line in signature)
        waiting_for_gpu=not own_process and "LOCK=busy" in output
        if signature!=last or waiting_for_gpu:
            last,changed=signature,time.monotonic()
        stalled=time.monotonic()-changed>1800 and status.get("State")=="Running"
        phase="stalled" if stalled else ("waiting_gpu_or_startup" if not own_process else "computing")
        report(phase=phase,scheduler=status,progress=output,unchanged_seconds=round(time.monotonic()-changed))
        if stalled:
            if "EXIT=0" not in wsl(f"cd {remote}\nif test -f {exit_file}; then printf 'EXIT='; cat {exit_file}; fi",
                                  capture_output=True).stdout.splitlines():
                powershell(f"Stop-ScheduledTask -TaskName '{name}' -ErrorAction Stop")
            raise TimeoutError(f"{name}: no persisted progress for 30 minutes; retry from checkpoint")
        if status.get("State") not in {"Queued","Running"}:
            raise RuntimeError(f"{name}: inactive task without durable successful exit: {status}")
        time.sleep(30)
    raise TimeoutError(name)


def teacher(name, report):
    number=int(name.split("-")[1])
    wave=P/f"teacher-wave-{number:03}"
    remote=f"{WINDOWS}/{wave.name}"
    task=f"CookWhat-Vision300-Teachers-Wave{number:03}"
    reference=wave/"reference.jsonl"
    if not reference.exists():
        report(phase="freezing_candidates")
        all_prior=[p for p in sorted(P.glob("teacher-wave-*/reference.jsonl")) if p.parent!=wave]
        sources=[P/name for name in TEACHER_SOURCES
                 if (P/name/"assets.jsonl").exists()]
        if number >= 1000:
            from scripts.vision_siglip_cycle import teacher_sources
            sources = teacher_sources(P, number - 1000)
        old={r.get("original_sha256",r["sha256"]) for p in all_prior for r in rows(p)}
        old.update(r["sha256"] for path in P.glob("teacher-wave-*/rejected-decode.jsonl") for r in rows(path))
        novel={r["sha256"] for source in sources for r in rows(source/"assets.jsonl")} - old
        if not novel:
            return 2,{"new_source_candidates":len(novel)}
        for source in sources:
            if not (source/"assets.jsonl").exists():
                raise FileNotFoundError(source)
        try:
            with (S / "cycle-source-isolation.lock").open("a") as isolation:
                fcntl.flock(isolation, fcntl.LOCK_EX)
                python("scripts.vision_supervisor_stage",wave,TARGETS,timeout=3600)
        except subprocess.CalledProcessError as error:
            if error.returncode != 4:
                raise
            return 2, {"reason":"No decodable eligible candidates; waiting for acquisition"}
    record_count=sum(1 for _ in rows(reference))
    if not record_count:
        return 2,{"reason":"No eligible candidates"}
    archived=(wave/"evidence.final.summary.json")
    if archived.exists():
        result=json.loads(archived.read_text())
        if result["frozen"]==result["dino"]==result["internvl"]==record_count:
            return 0,result
    status=task_state(task)
    if status.get("State") not in {"Running","Queued"}:
        report(phase="transferring",images=record_count)
        sha_marker=wave/"transferred.sha256"
        reference_hash=digest(reference)
        if not sha_marker.exists() or sha_marker.read_text().strip()!=reference_hash:
            worker=(P/"teacher-wave-003/run.sh").read_text().replace('trap ', 'if grep -qx 0 exit-code 2>/dev/null; then exit 0; fi\nrm -f exit-code\ntrap ',1)
            (wave/"run.sh").write_text(worker)
            (wave/"benchmark.py").write_bytes(Path("scripts/benchmark_ingredient_lists.py").read_bytes())
            with subprocess.Popen(["tar","-cf","-","-C",str(P),wave.name],stdout=subprocess.PIPE) as archive:
                ssh(f"{WSL} -- tar -xf - -C {WINDOWS}",stdin=archive.stdout,timeout=1200)
                archive.stdout.close()
                if archive.wait()!=0:
                    raise RuntimeError("Teacher archive transfer failed")
            check=ssh(f"{WSL} -- sha256sum {remote}/reference.jsonl",capture_output=True,text=True).stdout.split()[0]
            if reference_hash!=check:
                raise ValueError("Frozen reference hash mismatch")
            sha_marker.write_text(reference_hash)
        # Reuse a completed remote job if a reboot interrupted collection.
        terminal=wsl(f"cd {remote}\ncat exit-code 2>/dev/null || true\n",capture_output=True).stdout.strip()
        if terminal!="0":
            jobs=json.loads((S/"state.json").read_text())["jobs"]
            if any(key.startswith("student-") and data.get("status") in {"dispatching","running"}
                   for key,data in jobs.items()):
                return 2, {"reason":"Training owns or is queued for the GPU; teacher input is frozen"}
            wsl(f"cd {remote}\nif test -f exit-code; then cp exit-code exit-code.previous; rm exit-code; fi\n")
            schedule(task,f"{remote}/run.sh")
            time.sleep(8)
    terminal=watch(task,remote,["dino.jsonl","internvl.jsonl","dino.log","internvl.log"],report,
                   pattern=f"{wave.name}/benchmark.py")
    report(phase="collecting",**terminal)
    hashes={x:pull(f"{remote}/{x}",wave/x) for x in ("dino.jsonl","internvl.jsonl")}
    result=fuse(wave,json.loads((REEVAL/"aliases.json").read_text()),wave/"evidence.final.jsonl")
    if not (result["frozen"]==result["dino"]==result["internvl"]==record_count):
        raise ValueError("Teacher coverage incomplete")
    observed=set()
    calibration_path=wave/"calibration-candidates.jsonl"
    calibration_temp=calibration_path.with_suffix(".tmp")
    with calibration_temp.open("w") as stream:
        evidence=rows(wave/"evidence.final.jsonl")
        # Prefer conflicts and keep one image per source/class group.
        for item in sorted(evidence,key=lambda x:(x["semantic_supports_hint"],x["source_hint"],x["sha256"])):
            key=(item["source_hint"],item["source_group_id"])
            if key in observed:
                continue
            observed.add(key)
            stream.write(json.dumps({k:item[k] for k in ("id","sha256","source_hint","source_license",
                         "source_group_id","semantic_supports_hint","source_url")},ensure_ascii=False)+"\n")
    calibration_temp.replace(calibration_path)
    result={**result,"hashes":hashes,"training_eligible":0,
            "quality_scope":"Bronze, awaiting source/class calibration",
            "calibration_candidates":len(observed)}
    temporary=archived.with_suffix(".tmp")
    temporary.write_text(json.dumps(result,ensure_ascii=False))
    temporary.replace(archived)
    return 0,result


def private(report):
    script=(B/"private-acceptance.sh").read_text()
    script=script.replace('cd "$(dirname "$0")/../../../.."','cd '+shlex.quote(str(Path.cwd())))
    script=script.replace('"$job/private-acceptance.log"','"$job/private-student02.log"').replace("private-acceptance.exit","private-student02.exit")
    script=script.replace("collect-student.exit","collect-absence.exit").replace("dfine-beta-v1","dfine-beta-absence-v1")
    script=script.replace("student-private.json","student02-private.json").replace("private-e2e.json","student02-private-e2e.json")
    report(phase="private_socket_regression")
    subprocess.run(["bash","-s"],input=script,text=True,check=True,timeout=450)
    report(phase="targeted_regression_tests")
    python("pytest","-q","tests/vision/test_hybrid.py","tests/vision/test_schemas.py","tests/vision/test_preprocessing.py",timeout=120)
    data=json.loads((B/"student02-private-e2e.json").read_text())
    return 0,{"socket_photos":len(data["per_image"]),"p95_seconds":data["p95"],
              "promotion":"held_for_model_quality","report":str(B/"student02-private-e2e.json")}


def execute(name, report):
    if name.startswith("siglip-cycle-"):
        if name.rsplit("-", 1)[-1] in {"teacher", "fit", "recheck", "evaluate"}:
            require_windows_storage()
        from scripts.vision_siglip_cycle import execute_cycle
        return execute_cycle(name, report)
    if name in {"siglip-followup-prepare-04", "siglip-followup-fit-04", "siglip-followup-evaluate-04"}:
        from scripts.vision_siglip_bulk_job import evaluate, fit, prepare
        if name == "siglip-followup-evaluate-04":
            return evaluate(report, "bulk-04", extended=True, supplemental=True, followup=True)
        return (prepare if name == "siglip-followup-prepare-04" else fit)(report, "bulk-04")
    if name == "siglip-followup-coverage":
        from scripts.vision_siglip_bulk_job import summarize_followup
        return summarize_followup()
    if name == "siglip-followup-acquire-compact":
        from scripts.vision_siglip_bulk_job import acquire_tail
        return acquire_tail(report, "followup")
    if name == "siglip-followup-collect":
        from scripts.stage_siglip_extended_holdout import ROOT, run
        directory = ROOT / "followup-holdout"
        if not (directory / "summary.json").exists():
            report(phase="collecting_remaining_independent_holdout")
            run(directory, followup=True)
        return 0, json.loads((directory / "summary.json").read_text())
    if name in {"siglip-followup-evaluate-02", "siglip-followup-evaluate-03"}:
        from scripts.vision_siglip_bulk_job import evaluate
        return evaluate(report, "bulk-" + name[-2:], extended=True, supplemental=True, followup=True)
    if name == "siglip-holdout-grocery":
        from scripts.stage_grocery_holdout import OUTPUT, run
        summary = OUTPUT / "summary.json"
        return 0, json.loads(summary.read_text()) if summary.exists() else run()
    if name.startswith("siglip-delta-"):
        from scripts.stage_siglip_delta_source import DEST, run
        from scripts.vision_siglip_bulk_job import evaluate, fit, prepare
        phase = name.removeprefix("siglip-delta-")
        if phase == "source":
            result = DEST / "summary.json"
            return 0, json.loads(result.read_text()) if result.exists() else run()
        if phase == "evaluate":
            return evaluate(report, "bulk-03", extended=True)
        return {"prepare": prepare, "fit": fit}[phase](report, "bulk-03")
    if name == "siglip-holdout-prepare":
        from scripts.stage_siglip_extended_holdout import run
        directory = Path("data/staging/vision-300-agile/extended-holdout")
        if not (directory / "summary.json").exists():
            report(phase="building_independent_holdout_for_missing_classes")
            run(directory)
        return 0, json.loads((directory / "summary.json").read_text())
    if name in {"siglip-holdout-evaluate", "siglip-holdout-evaluate-plus"}:
        from scripts.vision_siglip_bulk_job import evaluate
        return evaluate(report, "bulk-02", extended=True, supplemental=name.endswith("-plus"))
    if name.startswith("siglip-bulk-"):
        from scripts.vision_siglip_bulk_job import acquire_tail, evaluate, fit, prepare
        phase = name.removeprefix("siglip-bulk-")
        campaign = "bulk-02" if phase.endswith("-02") else "bulk-01"
        return {"prepare": prepare, "fit": fit, "evaluate": evaluate,
                "tail": acquire_tail}[phase.removesuffix("-02")](report, campaign)
    if name.startswith("siglip-validation-"):
        from scripts.vision_siglip_expansion_job import validate
        return validate(name.removeprefix("siglip-validation-"), report)
    if name == "agile-cohort-refresh":
        from scripts.vision_siglip_expansion_job import refresh
        return refresh(report)
    if name.startswith("siglip-expansion-"):
        from scripts.vision_siglip_expansion_job import run
        return run(name, report)
    if name in {"agile-coverage", "agile-coverage-refresh", "agile-wide-coverage"}:
        return coverage(report)
    if name == "agile-wide-presence":
        return wide_presence(report)
    if name == "agile-presence":
        return presence_acquisition(report, tail=True, aliases=True, repair_tail=True, agile=True)
    if name == "loss-repair-cycle":
        from scripts.vision_loss_repair_cycle import run
        return run(S, REEVAL, report)
    actions={"adopt":adopt,"coverage":coverage,"acquisition":acquisition,"calibrate":calibration,
             "student02-private":private,"training-input":training_input,"presence-acquisition":presence_acquisition,"absence-scale":absence_scale,"background-scale":background_scale,
             "presence-tail":lambda cb:presence_acquisition(cb,tail=True),
             "presence-alias":lambda cb:presence_acquisition(cb,tail=True,aliases=True),
             "presence-repair-tail":lambda cb:presence_acquisition(cb,tail=True,aliases=True,repair_tail=True),
             "calibrated-scale":calibrated_scale}
    if name.startswith("teacher-"):
        return teacher(name,report)
    if name.startswith("student-"):
        return student(name,report)
    return actions[name](report)


def training_input(report):
    approved=S/"approved-training"
    approved.mkdir(exist_ok=True)
    inbox=S/"training-inputs"
    inbox.mkdir(exist_ok=True)
    from scripts.build_vision300_weak_fixture import build, POLICY
    signature=hashlib.sha256()
    for path in sorted(P.glob("teacher-wave-*/evidence.final.summary.json")):
        signature.update(path.parent.name.encode())
        signature.update(path.read_bytes())
    signature.update(TARGETS.read_bytes())
    signature.update(Path("scripts/build_vision300_weak_fixture.py").read_bytes())
    frozen=inbox/("weak-"+signature.hexdigest()[:16])
    existing=[p for p in inbox.glob("weak-*/quality-receipt.json") if p.parent!=frozen]
    if not (frozen/"quality-receipt.json").exists():
        # Keep a versioned cohort and avoid retraining for tiny changes after the first run.
        if not existing or sum(1 for _ in P.glob("teacher-wave-*/evidence.final.summary.json")) >= (
                max(json.loads(p.read_text()).get("wave_count",0) for p in existing)+5):
            report(phase="building_weak_training")
            print(json.dumps(build(P,TARGETS,REEVAL/"roster.jsonl",frozen)),flush=True)
            quality=frozen/"quality-receipt.json"
            data=json.loads(quality.read_text())
            data["wave_count"]=sum(1 for _ in P.glob("teacher-wave-*/evidence.final.summary.json"))
            temporary=quality.with_suffix(".tmp")
            temporary.write_text(json.dumps(data))
            temporary.replace(quality)
    fixtures=[]
    comparison=S/"loss-repair-comparison.json"
    accepted_policy=json.loads(comparison.read_text()).get("accepted_training_policy") if comparison.exists() else None
    for source in sorted(inbox.glob("*/quality-receipt.json")):
        data=json.loads(source.read_text())
        folder=source.parent
        manifest=folder/"manifest.json"
        if data.get("policy") not in {"cookwhat-source-calibrated-partial-v1", POLICY} or not manifest.is_file():
            continue
        sha=digest(manifest)
        if sha!=data.get("manifest_sha256") or not data.get("audit_sha256"):
            continue
        if data.get("policy")==POLICY and digest(folder/"weak-audit.json")!=data["audit_sha256"]:
            continue
        name=sha[:16]
        approval=approved/f"{name}.json"
        if not approval.exists() and accepted_policy:
            from scripts.vision_loss_repair_cycle import VERIFIED_INCLUSIONS, repair_hierarchical_absence
            manifest,sha,_=repair_hierarchical_absence(manifest,S,VERIFIED_INCLUSIONS)
            name=sha[:16]
            approval=approved/f"{name}.json"
        if not approval.exists() and accepted_policy:
            from scripts.vision_supervisor import save
            save(approval, {"manifest":str(manifest),"sha256":sha,"warm_start":data.get("warm_start"),
                            "matched_negatives":True,"repair_loss":accepted_policy})
        if approval.exists():
            fixtures.append(name)
    return 2,{"approved_manifests":fixtures,
              "reason":("Waiting for a changed input cohort" if accepted_policy
                        else "Weak cohorts can be built while the corrected objective is evaluated")}


def absence_scale(report):
    """Reuse the latest cohort and expand only verified negative supervision."""
    from scripts.build_vision300_absence_fixture import build
    approved=json.loads((S/"approved-training/f967b73d6c77ffe7.json").read_text())
    base=Path(approved["manifest"])
    if digest(base)!=approved["sha256"]:
        raise ValueError("Base training cohort changed")
    target=S/"training-inputs"/"absence-scale-f967b73d6c77ffe7"
    report(phase="joining_verified_absences")
    details=build(P,base,TARGETS,target)
    receipt=json.loads((target/"quality-receipt.json").read_text())
    name=receipt["manifest_sha256"][:16]
    temporary=S/"approved-training"/(name+".tmp")
    temporary.write_text(json.dumps({"manifest":str(target/"manifest.json"),
        "sha256":receipt["manifest_sha256"],"warm_start":receipt["warm_start"]}))
    temporary.replace(S/"approved-training"/(name+".json"))
    return 0,{**details,"student_job":f"student-{name}"}


def background_scale(report):
    from scripts.build_vision300_background_fixture import build, WARM
    approved=json.loads((S/"approved-training"/(WARM+".json")).read_text())
    base=Path(approved["manifest"])
    if digest(base)!=approved["sha256"]:
        raise ValueError("Base training cohort changed")
    target=S/"training-inputs"/"background-scale"
    report(phase="acquiring_verified_background")
    details=build(P,base,TARGETS,REEVAL/"roster.jsonl",target)
    receipt=json.loads((target/"quality-receipt.json").read_text())
    name=receipt["manifest_sha256"][:16]
    temporary=S/"approved-training"/(name+".tmp")
    temporary.write_text(json.dumps({"manifest":str(target/"manifest.json"),
        "sha256":receipt["manifest_sha256"],"warm_start":WARM}))
    temporary.replace(S/"approved-training"/(name+".json"))
    return 0,{**details,"student_job":f"student-{name}"}


def calibrated_scale(report):
    """Reuse the completed visual cohort for a distinct object-query objective."""
    base=S/"training-inputs"/"background-scale"
    receipt=json.loads((base/"quality-receipt.json").read_text())
    manifest=base/"manifest.json"
    if digest(manifest)!=receipt["manifest_sha256"] or digest(base/"weak-audit.json")!=receipt["audit_sha256"]:
        raise ValueError("Background cohort receipt mismatch")
    output=S/"training-inputs"/"calibrated-scale"
    output.mkdir(exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    rows_=json.loads(manifest.read_text())
    for row in rows_:
        dest=output/row["path"]
        if not dest.exists():
            __import__("os").link(base/row["path"],dest)
    payload=json.dumps(rows_,ensure_ascii=False,separators=(",",":")).encode()
    audit=(base/"weak-audit.json").read_bytes()
    checksum=hashlib.sha256(payload).hexdigest()
    for filename,data in (
        ("manifest.json",payload),("weak-audit.json",audit),
        ("quality-receipt.json",json.dumps({**receipt,"manifest_sha256":checksum,
                                          "matched_negatives":True}).encode()),
    ):
        path=output/filename
        tmp=path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    approved=S/"approved-training"
    approved.mkdir(exist_ok=True)
    job=approved/(checksum[:16]+".json")
    temporary=job.with_suffix(".tmp")
    temporary.write_text(json.dumps({"manifest":str(output/"manifest.json"),"sha256":checksum,
                                     "warm_start":receipt["warm_start"],"matched_negatives":True}))
    temporary.replace(job)
    return 0,{"manifest":str(output/"manifest.json"),"next_student":"student-"+checksum[:16]}


def student(name, report):
    from PIL import Image, ImageOps
    from scripts.build_vision300_beta_fixture import perceptual, safe_box
    record=json.loads((S/"approved-training"/(name.removeprefix("student-")+".json")).read_text())
    manifest=Path(record["manifest"])
    if digest(manifest)!=record["sha256"]:
        raise ValueError(f"{name}: approved manifest hash changed")
    cohort=json.loads(manifest.read_text())
    train=[r for r in cohort if r["split"]=="train"]
    dev=[r for r in cohort if r["split"]=="dev"]
    if not train or not dev or any(r["grade"]!="Gold" for r in dev):
        return 3,{"reason":"No independently verified development split"}
    classes={r["ingredient_id"] for r in json.loads(TARGETS.read_text())["targets"]}
    for field in ("sha256","group","id"):
        if {r[field] for r in train}&{r[field] for r in dev}:
            return 3,{"reason":f"Split overlap: {field}"}
    warm=record.get("warm_start")
    if warm:
        prior=json.loads((S/"approved-training"/(warm+".json")).read_text())
        previous=Path(prior["manifest"])
        result=json.loads((S/f"student-{warm}.result.json").read_text())
        if digest(previous)!=prior["sha256"] or result.get("code")!=0:
            return 3,{"reason":"Warm-start fixture was not previously verified"}
        original=json.loads(previous.read_text())
        def stable(row):
            return {key:value for key,value in row.items()
                    if key not in {"verified_absent","absence_review_evidence"}}
        if list(map(stable,cohort[:len(original)]))!=list(map(stable,original)):
            return 3,{"reason":"Warm-start fixture changed visual inputs or splits"}
        holdouts=[perceptual(manifest.parent/r["path"])[0] for r in dev]
        holdouts.extend(perceptual(REEVAL/r["path"])[0] for r in rows(REEVAL/"roster.jsonl"))
        for row in cohort[len(original):]:
            asset=manifest.parent/row["path"]
            if (row["split"]!="train" or row["boxes"] or not row.get("verified_absent")
                    or not row.get("license") or not row.get("source_url")
                    or not asset.resolve().is_relative_to(manifest.parent.resolve())
                    or digest(asset)!=row["sha256"]):
                return 3,{"reason":f"Invalid background sample: {row['id']}"}
            fingerprint,size=perceptual(asset)
            if tuple(row["size"])!=size or any((fingerprint^h).bit_count()<=6 for h in holdouts):
                return 3,{"reason":f"Background sample geometry or evaluation overlap: {row['id']}"}
        for row in train:
            absent=set(row.get("verified_absent",[]))
            if absent and (not row.get("absence_review_evidence") or
                    absent & {b["ingredient_id"] for b in row["boxes"]}):
                return 3,{"reason":f"Conflicting absence evidence: {row['id']}"}
    else:
        for index,r in enumerate(cohort):
            if index % 250 == 0:
                report(phase="verifying_training_assets",completed=index,total=len(cohort))
            path=manifest.parent/r["path"]
            if not path.resolve().is_relative_to(manifest.parent.resolve()) or digest(path)!=r["sha256"]:
                return 3,{"reason":f"Unconfined or changed asset: {r['id']}"}
            with Image.open(path) as src:
                size=ImageOps.exif_transpose(src).size
            if size!=tuple(r["size"]) or any(not safe_box(b,*size,classes) for b in r["boxes"]):
                return 3,{"reason":f"Bad annotation geometry: {r['id']}"}
            if r["grade"] not in {"Gold","Silver","Bronze"} or not r.get("license") or not r.get("source_url"):
                return 3,{"reason":f"Missing provenance: {r['id']}"}
        development=[perceptual(manifest.parent/r["path"])[0] for r in dev]
        development.extend(perceptual(REEVAL/r["path"])[0] for r in rows(REEVAL/"roster.jsonl"))
        train_hashes=[perceptual(manifest.parent/r["path"])[0] for r in train]
        if any((candidate^h).bit_count()<=6 for candidate in train_hashes for h in development):
            return 3,{"reason":"Perceptual split overlap"}
    folder=S/name
    folder.mkdir(exist_ok=True)
    remote=f"{WINDOWS}/{name}"
    task=f"CookWhat-Vision300-{name}"
    if task_state(task).get("State") not in {"Running","Queued"}:
        report(phase="transferring_verified_training")
        remote_exit=wsl(f"cat {remote}/results/exit-code 2>/dev/null || true\n",capture_output=True).stdout.strip()
        if remote_exit!="0":
            wsl(f"mkdir -p {remote}\nrm -f {remote}/results/exit-code\n")
            run=(P/"beta-fixture-v1/run.sh").read_text().replace(
                'trap ', 'if grep -qx 0 results/exit-code 2>/dev/null; then exit 0; fi\nrm -f results/exit-code\ntrap ',1)
            if any(row["grade"]=="Bronze" for row in train):
                run=run.replace("--epochs 8","--epochs 5")
            warm=record.get("warm_start")
            if warm:
                if warm not in {"f967b73d6c77ffe7","637a66cb35f7ab68"}:
                    raise ValueError("Unknown warm-start model")
                predecessor=f"{WINDOWS}/student-{warm}/results/dfine-beta-v1/model"
                expected=digest(S/f"student-{warm}"/"model/model.safetensors")
                actual=ssh(f"{WSL} -- sha256sum {predecessor}/model.safetensors",
                           capture_output=True,text=True).stdout.split()[0]
                if actual!=expected:
                    raise ValueError("Warm-start model hash mismatch")
                run=run.replace('"$d/dfine"',f'"{predecessor}"').replace("--epochs 5","--epochs 2")
            if record.get("matched_negatives"):
                run=run.replace("--balanced","--balanced --matched-negatives")
            repair_loss=record.get("repair_loss","legacy")
            if repair_loss not in {"all-matches", "trusted-matches", "geometry-matches", "legacy"}:
                raise ValueError("Unregistered normalization experiment")
            run=run.replace("--balanced", f"--balanced --repair-loss {repair_loss}")
            (folder/"run.sh").write_text(run)
            names=[manifest.name]
            if warm:
                pixel_source=record.get("pixel_source",warm)
                if pixel_source not in {warm,"62be2e7fc2eba101"}:
                    raise ValueError("Unknown frozen pixel source")
                prior=json.loads((S/"approved-training"/(pixel_source+".json")).read_text())
                prior_manifest=Path(prior["manifest"])
                copied={(r["path"],r["sha256"]) for r in json.loads(prior_manifest.read_text())}
                # The cohort only adds class-absence metadata. Reuse immutable remote pixels.
                names.extend(sorted({r["path"] for r in cohort if (r["path"],r["sha256"]) not in copied}))
                source=f"{WINDOWS}/student-{pixel_source}"
                remote_manifest=ssh(f"{WSL} -- sha256sum {source}/manifest.json",capture_output=True,text=True).stdout.split()[0]
                if digest(prior_manifest)!=remote_manifest:
                    raise ValueError("Remote source manifest hash mismatch")
                wsl(f"set -e\nmkdir -p {remote}/images\ncp -aln {source}/images/. {remote}/images/\n")
            else:
                names.extend(sorted({r["path"] for r in cohort}))
            with subprocess.Popen(["tar","-cf","-","-C",str(manifest.parent),*names,
                                   "-C",str(folder.resolve()),"run.sh","-C",str(Path.cwd()),
                                   "scripts/train_vision100_detector_experiment.py",
                                   "scripts/vision_partial_query_loss.py"],stdout=subprocess.PIPE) as pipe:
                ssh(f"{WSL} -- tar -xf - -C {remote}",stdin=pipe.stdout,timeout=1200)
                pipe.stdout.close()
                if pipe.wait()!=0:
                    raise RuntimeError("Training pack transfer failed")
            if manifest.name!="manifest.json":
                wsl(f"cd {remote}\ncp {shlex.quote(manifest.name)} manifest.json\n")
            schedule(task,f"{remote}/run.sh")
            time.sleep(8)
    terminal=watch(task,remote,["results/job.log","results/dfine-beta-v1/last.pt"],report,
                   exit_file="results/exit-code",pattern="train_vision100_detector_experiment")
    report(phase="collecting_model",**terminal)
    model=folder/"model"
    model.mkdir(exist_ok=True)
    from scripts.vision_supervisor import load, save
    collection=folder/"collection.json"
    collected=load(collection)
    files=("model/model.safetensors","model/config.json","model/preprocessor_config.json",
           "experiment.json","dev.json")
    for entry in files:
        target=folder/entry
        if not (target.is_file() and collected.get(entry)==digest(target)):
            collected[entry]=pull(f"{remote}/results/dfine-beta-v1/{entry}",target)
            save(collection,collected)
    env={**__import__("os").environ,**MODEL_ENV}
    roster=REEVAL/"roster.jsonl"
    evaluation=folder/"evaluation.json"
    saved=load(evaluation)
    identity={"weights_sha256":collected["model/model.safetensors"],"roster_sha256":digest(roster),
              "provider_sha256":digest(Path("backend/app/vision/providers/food_student.py")),
              "raw_probe_sha256":digest(Path("scripts/probe_vision100_backbone.py")),
              "private_runner_sha256":digest(B/"private-acceptance.sh")}
    if saved.get("inputs")!=identity:
        saved={"inputs":identity}
    diagnostic=folder/"pi-diagnostic.json"
    if not (diagnostic.is_file() and saved.get(diagnostic.name)==digest(diagnostic)):
        report(phase="whole_photo_diagnostics",**identity)
        python("scripts.probe_vision100_backbone",model,roster,diagnostic,"--device","cpu",env=env,timeout=300)
        saved[diagnostic.name]=digest(diagnostic)
        save(evaluation,saved)
    # The same bounded private queue and score gate is also applied to the new student.
    script=(B/"private-acceptance.sh").read_text()
    script=script.replace('cd "$(dirname "$0")/../../../.."','cd '+shlex.quote(str(Path.cwd())))
    script=script.replace('job="$p/beta-production"',f'job="{folder}"')
    script=script.replace('d'+'irectory=p/\'results/dfine-beta-v1\'','directory=p')
    script=script.replace("results/dfine-beta-v1/model","model")
    script=script.replace("'thresholds':{label:0.35", "'margin':0.10,'max_ingredients':6,'thresholds':{label:0.55")
    private_output=folder/"private-e2e.json"
    if not (private_output.is_file() and saved.get(private_output.name)==digest(private_output)):
        report(phase="private_whole_photo_upload",**identity)
        (folder/"collect-student.exit").write_text("0\n")
        subprocess.run(["bash","-s"],input=script,text=True,check=True,timeout=450)
        saved[private_output.name]=digest(private_output)
        save(evaluation,saved)
    python("pytest","-q","tests/vision/test_hybrid.py","tests/vision/test_schemas.py","tests/vision/test_preprocessing.py",
           "tests/vision/test_loss_repair_cycle.py",timeout=120)
    return 0,{"weights_sha256":digest(model/"model.safetensors"),
              "private_report":str(folder/"private-e2e.json"),"promotion":"private validation only"}

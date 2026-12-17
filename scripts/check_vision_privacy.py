"""Check actual Linux process limits for the public photo path."""
import argparse
import subprocess
from pathlib import Path

proc = Path("/proc")
root = Path("/sys/fs/cgroup")


def check(unit):
    pid = int(subprocess.check_output(["systemctl", "show", unit, "-p", "MainPID", "--value"], text=True).strip())
    if not pid:
        return [f"{unit}: inactive"]
    process = proc / str(pid)
    relative = next(line[3:] for line in (process / "cgroup").read_text().splitlines() if line.startswith("0::"))
    cgroup = root / relative.lstrip("/")
    failures = []
    limit = cgroup / "memory.swap.max"
    if not limit.is_file() or limit.read_text().strip() != "0":
        failures.append(f"{unit}: memory.swap.max missing or not zero")
    swap = cgroup / "memory.swap.current"
    if not swap.is_file() or swap.read_text().strip() != "0":
        failures.append(f"{unit}: memory.swap.current missing or nonzero")
    processes = {pid}
    for path in [cgroup / "cgroup.procs", *cgroup.glob("**/cgroup.procs")]:
        processes.update(map(int, path.read_text().split()))
    for child in processes:
        path = proc / str(child) / "limits"
        if not path.exists():
            continue
        core = next(line.removeprefix("Max core file size").split()
                    for line in path.read_text().splitlines() if line.startswith("Max core file size"))
        if core[:2] != ["0", "0"]:
            failures.append(f"{unit}: core file limit allows dumps (pid {child})")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units", nargs="*", default=["cloudflared.service", "mainweb.service",
                                                    "cookwhat-v1.service", "cookwhat-vision.service"])
    args = parser.parse_args()
    failures = [failure for unit in args.units for failure in check(unit)]
    if (proc / "sys/kernel/core_pattern").read_text().startswith("|"):
        failures.append("Core dumps are piped to a handler. Verify its storage policy independently.")
    for failure in failures:
        print(failure)
    if failures:
        raise SystemExit(1)
    print("Effective cgroup swap and process core file limits passed.")


if __name__ == "__main__":
    main()

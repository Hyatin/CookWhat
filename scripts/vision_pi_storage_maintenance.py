"""Archive expired CookWhat acceptance logs and remove their temporary browser profiles."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import stat
from time import time

ARCHIVE = Path("data/staging/vision-maintenance-logs")
TEMP = Path("/tmp")


def live_paths():
    paths = []
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if process.stat().st_uid != os.getuid():
                continue
            paths.extend((process / "cmdline").read_bytes().split(b"\0"))
            for link in (process / "cwd", *(process / "fd").iterdir()):
                try:
                    paths.append(os.fsencode(os.readlink(link)))
                except OSError:
                    continue
        except OSError:
            continue
    return paths


def archive_log(source, destination):
    temporary = destination.with_suffix(".tmp")
    with source.open("rb") as original, gzip.open(temporary, "wb") as archive:
        shutil.copyfileobj(original, archive)
    with temporary.open("rb") as archived:
        os.fsync(archived.fileno())
    temporary.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be at least one")
    cutoff = time() - args.days * 86400
    active = live_paths()
    ARCHIVE.mkdir(mode=0o700, parents=True, exist_ok=True)
    for folder in sorted(TEMP.glob("cookwhat-mvp-acceptance.*")):
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mtime >= cutoff or any(os.fsencode(folder) in p for p in active)):
            continue
        if not (folder / "chromium.log").is_file() or not (folder / "Default").is_dir():
            continue
        for name in ("chromium.log", "acceptance.log"):
            source = folder / name
            if source.is_file() and not source.is_symlink():
                archive_log(source, ARCHIVE / f"{folder.name}-{name}.gz")
        shutil.rmtree(folder)
        print(json.dumps({"cleaned": str(folder), "logs": str(ARCHIVE)}))


if __name__ == "__main__":
    main()

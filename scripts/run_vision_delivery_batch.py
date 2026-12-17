"""Calibrate a frozen assessed portfolio without interrupting training acquisition."""
import argparse
from pathlib import Path

from scripts.vision_siglip_calibration import run_trials
from scripts.vision_siglip_cycle import ROOT, load
from scripts.vision_siglip_cycle_package import prepare_package
from scripts.vision_siglip_expansion import write
from scripts.vision_supervisor_jobs import require_windows_storage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cycle")
    parser.add_argument("batch")
    parser.add_argument("--reuse-calibration", type=Path)
    args = parser.parse_args()
    require_windows_storage()
    source = ROOT / args.cycle
    work = ROOT / args.batch
    work.mkdir(exist_ok=True)
    assessments = load(source / "assessments.json")
    def report(**event):
        write(work / "heartbeat.json", event)
        print(event, flush=True)

    audit = work / "release-audit"
    if not (audit / "release-class-evidence.json").exists():
        prepare_package(args.cycle, audit, assessments, report, audit_only=True)
    if args.reuse_calibration:
        calibration = work / "release-calibration"
        calibration.mkdir(exist_ok=True)
        for receipt in args.reuse_calibration.glob("*.json"):
            target = calibration / receipt.name
            if receipt.stem in assessments and not target.exists():
                write(target, load(receipt))
    run_trials(args.cycle, work, assessments, load(audit / "release-class-evidence.json"),
               report, packet_cycle=args.batch)
    receipt = prepare_package(args.cycle, work, assessments, report)
    write(work / "package-receipt.json", receipt)
    print(receipt, flush=True)


if __name__ == "__main__":
    main()

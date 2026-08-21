"""CLI for V2 dataset pipeline.

Usage:
    python -m backend.app.vision.fixed_detector_v2.cli init [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli import-v1 [--v1-dir DIR] [--v2-dir DIR] [--dry-run]
    python -m backend.app.vision.fixed_detector_v2.cli audit [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli dedup [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli build [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli report [--v2-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .pipeline import init_v2, import_v1, audit_candidates, dedup_candidates, build_v2
from .models import load_asset_manifest


DEFAULT_V1_DIR = Path("data/vision/fixed_detector")
DEFAULT_V2_DIR = Path("data/vision/fixed_detector_v2")
DEFAULT_CONFIG = Path("data/vision/fixed_detector_v2/configs/v2_config.json")


def load_config(config_path: Path) -> dict:
    with open(config_path) as f:
        return json.load(f)


def cmd_init(args):
    v2_dir = Path(args.v2_dir)
    init_v2(v2_dir)
    print(f"Initialized V2 directory at {v2_dir}")


def cmd_import_v1(args):
    v1_dir = Path(args.v1_dir)
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))
    dry_run = getattr(args, 'dry_run', False)

    if not v1_dir.exists():
        print(f"Error: V1 directory not found: {v1_dir}", file=sys.stderr)
        sys.exit(1)

    report = import_v1(v1_dir, v2_dir, config, dry_run=dry_run)
    print(f"Import report:")
    print(f"  Source scanned: {report['source_scanned']}")
    print(f"  Baseline selected: {report['baseline_selected']}")
    print(f"  Excluded (not in locked split): {report['excluded_not_in_locked_split']}")
    print(f"  Candidate assets before: {report['candidate_assets_before']}")
    print(f"  Candidate assets after: {report['candidate_assets_after']}")
    print(f"  Already present baseline: {report['already_present_baseline']}")
    print(f"  Newly copied baseline: {report['newly_copied_baseline']}")
    print(f"  Excluded seen again: {report['excluded_seen_again']}")
    print(f"  Errors: {report['errors']}")
    if report['error_details']:
        for err in report['error_details']:
            print(f"    - {err}")


def cmd_audit(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = audit_candidates(v2_dir, config)
    print(f"Audit report:")
    print(f"  Total assets: {report['total_assets']}")
    print(f"  Issues: {len(report['issues'])}")
    print(f"  Exact duplicates: {report['exact_duplicates']}")
    for issue in report['issues'][:10]:
        print(f"    - {issue}")


def cmd_dedup(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = dedup_candidates(v2_dir, config)
    print(f"Dedup report:")
    print(f"  Total assets: {report['total_assets']}")
    print(f"  Total groups: {report['total_groups']}")
    print(f"  Duplicate groups: {report['duplicate_groups']}")
    print(f"  Largest group: {report['largest_group_size']}")


def cmd_build(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = build_v2(v2_dir, config)
    if "error" in report:
        print(f"Error: {report['error']}", file=sys.stderr)
        sys.exit(1)

    print(f"Build report:")
    print(f"  Published train: {report['published_train']}")
    print(f"  Published dev: {report['published_dev']}")
    print(f"  Locked train: {report['locked_train']}")
    print(f"  Locked dev: {report['locked_dev']}")
    print(f"  Hard pass: {report['hard_pass']}")
    if report['violations']:
        print(f"  Violations:")
        for v in report['violations']:
            print(f"    - {v}")
    print(f"\nPer-class stats:")
    for cls, stats in report['per_class'].items():
        gap = stats.get('remaining_gap', 0)
        print(f"  {cls}: train={stats['effective_train']}/{stats['target_train']} "
              f"dev={stats['effective_dev']}/{stats['target_dev']} gap={gap}")


def cmd_report(args):
    v2_dir = Path(args.v2_dir)
    quality_dir = v2_dir / "quality"
    report_path = quality_dir / "QUALITY_REPORT.txt"
    if report_path.exists():
        print(report_path.read_text())
    else:
        print("No quality report found. Run 'build' first.", file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="V2 Dataset Pipeline")
    parser.add_argument("--v2-dir", default=str(DEFAULT_V2_DIR))
    parser.add_argument("--v1-dir", default=str(DEFAULT_V1_DIR))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init")
    p_import = sub.add_parser("import-v1")
    p_import.add_argument("--dry-run", action="store_true", default=False)
    sub.add_parser("audit")
    sub.add_parser("dedup")
    sub.add_parser("build")
    sub.add_parser("report")

    args = parser.parse_args()

    cmds = {
        "init": cmd_init,
        "import-v1": cmd_import_v1,
        "audit": cmd_audit,
        "dedup": cmd_dedup,
        "build": cmd_build,
        "report": cmd_report,
    }

    if args.command in cmds:
        cmds[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()

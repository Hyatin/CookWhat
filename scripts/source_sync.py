#!/usr/bin/env python3
"""Source acquisition — clone/fetch external recipe sources and record manifests.

Usage:
    python scripts/source_sync.py howtocook
    python scripts/source_sync.py howtocook --update
"""
import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
MANIFESTS_DIR = DATA_DIR / "manifests"

SOURCES = {
    "howtocook": {
        "name": "howtocook",
        "display_name": "HowToCook (程序员做饭指南)",
        "repository": "https://github.com/Anduin2017/HowToCook.git",
        "local_path": RAW_DIR / "howtocook",
        "recipe_dirs": ["dishes"],
        "expected_license": "Unlicense",
    },
}


def run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )


def acquire_source(source_key: str, update: bool = False) -> dict:
    """Clone or update a source repository. Returns manifest dict."""
    cfg = SOURCES[source_key]
    local_path = Path(cfg["local_path"])
    manifest_path = MANIFESTS_DIR / f"{source_key}.json"

    if local_path.exists() and not update:
        # Already acquired, just read current state
        result = run_git(["rev-parse", "HEAD"], cwd=local_path)
        revision = result.stdout.strip()
        print(f"  ✓ 已存在: {local_path} (revision: {revision[:12]})")
    else:
        if local_path.exists() and update:
            print(f"  ↻ 更新: {local_path}")
            run_git(["fetch", "--all"], cwd=local_path)
            run_git(["reset", "--hard", "origin/HEAD"], cwd=local_path)
        else:
            print(f"  ↓ 克隆: {cfg['repository']}")
            local_path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["git", "clone", cfg["repository"], str(local_path)],
                capture_output=True, text=True, check=True,
            )

        result = run_git(["rev-parse", "HEAD"], cwd=local_path)
        revision = result.stdout.strip()

    # Verify license
    license_path = local_path / "LICENSE"
    if not license_path.exists():
        raise RuntimeError(f"LICENSE 文件不存在: {license_path}")

    license_text = license_path.read_text(encoding="utf-8").strip()
    license_id = _identify_license(license_text)
    if cfg["expected_license"] and license_id != cfg["expected_license"]:
        raise RuntimeError(
            f"License 不匹配: 期望 {cfg['expected_license']}, "
            f"实际 {license_id}\n"
            f"请检查 {license_path}"
        )

    # Build manifest
    manifest = {
        "source_id": cfg["name"],
        "source_name": cfg["display_name"],
        "repository": cfg["repository"],
        "revision": revision,
        "license": license_id,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
        "importer_version": "1.0.0",
        "recipe_dirs": cfg["recipe_dirs"],
    }

    # Write manifest
    MANIFESTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"  ✓ Manifest: {manifest_path}")

    return manifest


def _identify_license(text: str) -> str:
    """Identify common license from text content."""
    text_lower = text.lower()
    if "unlicense" in text_lower or "this is free and unencumbered software" in text_lower:
        return "Unlicense"
    if "mit license" in text_lower:
        return "MIT"
    if "apache license" in text_lower and "2.0" in text_lower:
        return "Apache-2.0"
    if "gnu general public license" in text_lower:
        if "version 3" in text_lower:
            return "GPL-3.0"
        return "GPL"
    return "UNKNOWN"


def main():
    parser = argparse.ArgumentParser(description="CookWhat Source Acquisition")
    parser.add_argument("source", choices=list(SOURCES.keys()), help="数据源名称")
    parser.add_argument("--update", action="store_true", help="更新到最新版本")
    args = parser.parse_args()

    print(f"\n{'='*40}")
    print(f"  Source Acquisition: {args.source}")
    print(f"{'='*40}\n")

    try:
        manifest = acquire_source(args.source, update=args.update)
        print(f"\n  ✓ 完成")
        print(f"    revision: {manifest['revision'][:12]}")
        print(f"    license:  {manifest['license']}")
    except Exception as e:
        print(f"\n  ✗ 失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

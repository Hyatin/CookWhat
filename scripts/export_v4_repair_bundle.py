"""Export the remaining bilingual review package with a recipe-only SQLite catalog."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from build_v4_release import file_digest, read_rows

ROOT = Path(__file__).resolve().parents[1]
GUIDE = """# CookWhat remaining recipe review

The JSONL contains only drafts that remain on hold. Each row has complete
Chinese and English content, the original SHA-256, currently resolved food
IDs and the linked rule IDs. Staged reference edits have bilingual textual
evidence and still need editor review. The catalog contains the admitted
recipes and canonical ontology only.

Start with content-report.json for rule definitions and both exact and
pairwise reason intersections. P rules identify pending gates. Q rules
identify concrete findings, including structural reference gaps. A missing
reference can mean either an existing step needs that link or the cooking
operation itself is incomplete.

Return edits keyed by draft_id and original_sha256. Preserve bilingual
steps, quantities, units, timing ranges, safety conditions and provenance.
Track actual procedure edits separately from reference-only edits. Keep
unresolved alternatives explicit and do not rewrite the entire corpus.

The SQLite catalog is a release candidate. Account data and deployment
configuration are absent. Content acceptance is per recipe. Production
user storage and authenticated deployment checks are separate gates.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content", type=Path)
    parser.add_argument("ontology", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    remaining = read_rows(args.content / "remaining-recipe-drafts-zh-en.jsonl")
    errors = read_rows(args.content / "remaining-error-ledger.jsonl")
    index = {row["draft_id"]: row for row in errors}
    if len(remaining) != len(errors) or len(index) != len(errors) or {r["draft_id"] for r in remaining} != index.keys():
        raise ValueError("Draft and diagnostic ledgers disagree")
    for row in remaining:
        if row.get("publishable") or not row["name_zh"] or not row["name_en"] or not row["ingredients"] or not row["steps"]:
            raise ValueError(f"Incomplete held draft: {row['draft_id']}")
        if row["repair_context"]["original_sha256"] != index[row["draft_id"]]["source_sha256"]:
            raise ValueError(f"Draft hash mismatch: {row['draft_id']}")
        for step in row["steps"]:
            if not step["text_zh"] or not step["text_en"]:
                raise ValueError(f"Missing bilingual step: {row['draft_id']}")
    files = [args.content / name for name in (
        "remaining-recipe-drafts-zh-en.jsonl", "remaining-error-ledger.jsonl",
        "equipment-and-method-mapping.jsonl", "content-report.json", "cookwhat-v4-content.sqlite",
    )]
    files += [args.ontology / name for name in ("catalog-mapping.jsonl", "reference-overrides.jsonl")]
    files += [ROOT / "data/mappings" / name for name in (
        "kitchen_equipment.json", "v4-content-reference-overrides.json", "v4-step-reference-terms.tsv",
        "v4-reference-aliases.tsv", "v4-reference-forms.tsv",
    )]
    catalog = args.content / "cookwhat-v4-content.sqlite"
    recorded = json.loads((args.content / "content-report.json").read_text())
    if file_digest(catalog) != recorded["candidate_sha256"]:
        raise ValueError("Candidate SQLite differs from the build report")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        path = Path(temp) / args.output.name
        checksums = []
        with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=8) as archive:
            for name, payload in [("README.md", GUIDE.encode()), *[(p.name, p.read_bytes()) for p in files]]:
                archive.writestr(ZipInfo(name), payload, compress_type=ZIP_DEFLATED, compresslevel=8)
                checksums.append((name, hashlib.sha256(payload).hexdigest()))
            archive.writestr(ZipInfo("SHA256SUMS"), "".join(f"{sha}  {name}\n" for name, sha in checksums))
        with ZipFile(path) as archive:
            if archive.testzip() is not None or any(
                hashlib.sha256(archive.read(name)).hexdigest() != sha for name, sha in checksums
            ):
                raise ValueError("Bundle verification failed")
        path.replace(args.output)
    print(json.dumps({"archive_sha256": file_digest(args.output), "drafts": len(remaining),
                      "archive": str(args.output), "verified_files": len(checksums)}, indent=2))


if __name__ == "__main__":
    main()

"""Start the candidate on a private Unix socket using the existing bounded queue."""
import argparse
import json
import os
from pathlib import Path

import uvicorn

from backend.app.vision.jobs import create_service
from backend.app.vision.packaging import ProductIndex, decode_barcodes, read_text
from backend.app.vision.providers.hybrid_candidate import HybridCandidate
from backend.app.vision.runtime import load_provider


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("beta_manifest", type=Path)
    parser.add_argument("taxonomy", type=Path)
    parser.add_argument("socket", type=Path)
    parser.add_argument("--product-index", type=Path)
    parser.add_argument("--ocr", type=Path)
    parser.add_argument("--corroboration-routes", type=Path)
    parser.add_argument("--student-manifest", type=Path)
    parser.add_argument("--student-only", action="store_true")
    args = parser.parse_args()
    if args.student_only and not args.student_manifest:
        parser.error("--student-only requires --student-manifest")
    if args.socket.exists():
        parser.error("Choose a fresh socket path")
    directory = args.socket.resolve().parent
    if not directory.is_dir() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        parser.error("The socket parent must be an owned private directory (0700)")
    os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.beta_manifest.resolve())
    modes = {r["ingredient_id"]: r["evidence_mode"] for r in json.loads(args.taxonomy.read_text())["classes"]}
    aliases = {"coca cola original": "可口可乐", "natuurlijk gebrouwen sojasaus": "soy_sauce",
               "naturally brewed soy sauce": "soy_sauce", "纯牛奶": "milk"}

    routes = json.loads(args.corroboration_routes.read_text()) if args.corroboration_routes else {}
    student = None
    if args.student_manifest:
        student = json.loads(args.student_manifest.read_text())
        scope_path = Path(__file__).resolve().parents[1] / "data/vision/hybrid/vision300-targets-v1.json"
        scope = {row["ingredient_id"]: row for row in json.loads(scope_path.read_text())["targets"]}
        if not set(student["thresholds"]) <= scope.keys():
            parser.error("Student thresholds contain a class outside the canonical Beta roster")
        for key in student["thresholds"]:
            modes.setdefault(key, "text" if scope[key]["evidence_requirement"] ==
                             "ocr_or_gtin_corroboration_required" else "direct")

    def load():
        detector = None
        if student:
            from backend.app.vision.providers.food_student import FoodStudent
            detector = FoodStudent(args.student_manifest.parent / student["model_dir"],
                                   student["thresholds"], student["weights_sha256"], modes,
                                   margin=student.get("margin",0.0), max_ingredients=student.get("max_ingredients",6))
        beta = None if args.student_only else load_provider()
        return HybridCandidate(
            modes, student=detector,
            crop_classifier=(lambda image: beta.recognize_with_progress(image, lambda _: None, lambda: False)) if beta else None,
            barcode_reader=decode_barcodes if args.product_index else None,
            product_index=ProductIndex(args.product_index) if args.product_index else None,
            ocr_reader=(lambda image: read_text(image, str(args.ocr))) if args.ocr else None,
            packaging_aliases=aliases, corroboration_routes=routes,
        )

    inherited = set(json.loads(args.beta_manifest.read_text())["classes"]) & modes.keys()
    if args.student_only:
        inherited.clear()
    if student:
        inherited.update(key for key, threshold in student["thresholds"].items() if threshold is not None and modes[key] != "text")
    inherited = {key for key in inherited if routes.get(key, {}).get("visual_exact_allowed", True)}
    supported = inherited | (set(aliases.values()) if args.ocr else set())
    uvicorn.run(create_service(load, supported_classes=tuple(sorted(supported))), uds=str(args.socket),
                access_log=False, proxy_headers=False)

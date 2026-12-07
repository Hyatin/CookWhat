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
    args = parser.parse_args()
    if args.socket.exists():
        parser.error("Choose a fresh socket path")
    directory = args.socket.resolve().parent
    if not directory.is_dir() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        parser.error("The socket parent must be an owned private directory (0700)")
    os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.beta_manifest.resolve())
    modes = {r["ingredient_id"]: r["evidence_mode"] for r in json.loads(args.taxonomy.read_text())["classes"]}
    aliases = {"coca cola original": "可口可乐", "natuurlijk gebrouwen sojasaus": "soy_sauce",
               "naturally brewed soy sauce": "soy_sauce", "纯牛奶": "milk"}

    def load():
        beta = load_provider()
        return HybridCandidate(
            modes, crop_classifier=lambda image: beta.recognize_with_progress(image, lambda _: None, lambda: False),
            barcode_reader=decode_barcodes if args.product_index else None,
            product_index=ProductIndex(args.product_index) if args.product_index else None,
            ocr_reader=(lambda image: read_text(image, str(args.ocr))) if args.ocr else None,
            packaging_aliases=aliases,
        )

    inherited = set(json.loads(args.beta_manifest.read_text())["classes"]) & modes.keys()
    supported = inherited | (set(aliases.values()) if args.ocr else set())
    uvicorn.run(create_service(load, supported_classes=tuple(sorted(supported))), uds=str(args.socket),
                access_log=False, proxy_headers=False)

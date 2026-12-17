"""Assemble the authorized full-head Beta release from frozen weights only."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np

from scripts.vision_siglip_cycle import ROOT, fits, load
from scripts.vision_siglip_cycle_package import copy_file, text_file, verified_base
from scripts.vision_siglip_expansion import digest, write

VERSION = "1.3.9"
BASE_COUNT = 52
TOTAL = 237


def build(bundle):
    base = verified_base()
    acceptance = load(base / "acceptance/complex.json")
    standard = set(acceptance["expectedSupported"])
    if len(standard) != BASE_COUNT:
        raise ValueError("Unexpected production standard coverage")
    if bundle.exists():
        raise FileExistsError(bundle)
    bundle.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "-al", str(base), str(bundle)], check=True)
    model = bundle / "cookwhat/model"
    policy_file = model / "beta-review-policy.json"
    config = load(policy_file)
    scores = {}
    votes = {}
    provenance = {}
    trials = ROOT / "cycle-000-delivery100-444/release-calibration"
    # Later fitted banks supersede archived weights for the same canonical ID.
    for fit_path in reversed(fits("cycle-999999")):
        bank = fit_path.parents[1].name
        fit = load(fit_path)
        weights = fit_path.with_name("bulk-heads.npz")
        if digest(weights) != fit["model_sha256"]:
            raise ValueError(f"{bank} model checksum mismatch")
        if fit["encoder_sha256"] != config["weights_sha256"]:
            raise ValueError(f"{bank} does not use the release encoder")
        trial_path = trials / f"{bank}.json"
        calibrated = {}
        if trial_path.exists():
            trial = load(trial_path)
            if trial["fit_sha256"] != digest(fit_path) or digest(Path(trial["assessment"])) != trial["assessment_sha256"]:
                raise ValueError(f"{bank} calibration checksum mismatch")
            calibrated = trial["classes"]
        with np.load(weights, allow_pickle=False) as archive:
            for index, key in enumerate(fit["classes"]):
                if key in standard or key in scores:
                    continue
                option = calibrated.get(key, {})
                accepted = option.get("outcome") == "heldout_improvement"
                margin = option["margin"] if accepted else 0
                scores[key] = (archive["vectors"][index], float(archive["floors"][index]) + margin)
                votes[key] = option["views"] if accepted else 2
                provenance[key] = dict(bank=bank, index=index, weights_sha256=fit["model_sha256"],
                                       margin=margin, calibration=str(trial_path) if accepted else None)

    verified_opt_in = ROOT / "cycle-000-cached-beta-verified/release-bundle/cookwhat/model"
    reference = load(verified_opt_in / "beta-review-policy.json")
    for bank in reference["experimental_extensions"]:
        weights = verified_opt_in / bank["prototype_extension"]
        if digest(weights) != bank["prototype_extension_sha256"]:
            raise ValueError("Verified preceding Beta weights changed")
        with np.load(weights, allow_pickle=False) as archive:
            for key in bank["prototype_enabled"]:
                if key not in scores:
                    raise ValueError(f"Verified optional class lacks a fitted head: {key}")
                i = bank["prototype_classes"].index(key)
                scores[key] = (archive["vectors"][i], float(archive["floors"][i]))
                votes[key] = reference.get("experimental_votes", {}).get(key, 2)
                provenance[key]["verified_beta_sha256"] = bank["prototype_extension_sha256"]

    labels = sorted(scores)
    if len(labels) != TOTAL - BASE_COUNT:
        raise ValueError(f"Unexpected full Beta coverage: {len(labels)} optional heads")
    weights = model / "beta-237-active.npz"
    np.savez(weights, vectors=np.stack([scores[key][0] for key in labels]),
             floors=np.asarray([scores[key][1] for key in labels], dtype=np.float32))
    config["experimental_extensions"] = [dict(prototype_extension=weights.name,
        prototype_extension_sha256=digest(weights), prototype_classes=labels, prototype_enabled=labels,
        prototype_mode="ranked", prototype_distractor_margin=0.0, prototype_minimum_similarity=.77)]
    config["experimental_default"] = True
    config["experimental_votes"] = votes
    config["candidate_alternatives"] = reference.get("candidate_alternatives", {})
    write(policy_file, config)

    # Keep the already measured standard candidate set on both private originals.
    outcomes = load(base.parent / "public-browser.json")["outcomes"]
    originals = {path: sorted(row["id"] for row in photo["candidates"] if row["tier"] != "experimental")
                 for batch in outcomes for path, photo in zip(batch["fixtures"], batch["photos"], strict=True)}
    for record in acceptance["originals"]:
        expected = originals[record["path"]]
        if not set(record["expected"]) <= set(expected) <= standard:
            raise ValueError("Unexpected production photo baseline")
        record["expected"] = expected
    acceptance.update(productVersion=VERSION, modelVersion="siglip2-presence-bulk-v10",
                      expectedExperimental=labels, experimentalDefault=True, preserveBaseline=sorted(standard))
    write(bundle / "acceptance/complex.json", acceptance)
    write(bundle / "acceptance/active-heads.json", dict(standard=sorted(standard), beta=provenance,
          encoder_sha256=config["weights_sha256"], total=TOTAL))
    for relative in ("backend/app/vision/providers/presence_policy.py", "backend/app/vision/runtime.py",
                     "backend/app/vision/jobs.py", "backend/app/web/vision_gateway.py",
                     "backend/app/web/index.html", "backend/app/web/static/app.js"):
        copy_file(Path(relative), bundle / "cookwhat" / relative)
    copy_file(Path("scripts/verify_vision_mvp_browser.mjs"), bundle / "acceptance/verify_vision_mvp_browser.mjs")
    ui = bundle / "cookwhat/backend/app/web/static/app.js"
    text_file(ui, ui.read_text().replace("1.3.5", VERSION))
    text_file(bundle / "RELEASE_VERSION", VERSION + "\n")
    checksum(bundle)


def checksum(bundle):
    files = [Path("RELEASE_VERSION")] + sorted(
        path.relative_to(bundle) for root in ("acceptance", "cookwhat", "mainweb")
        for path in (bundle / root).rglob("*") if path.is_file())
    text_file(bundle / "SHA256SUMS", "".join(f"{digest(bundle / path)}  {path}\n" for path in files))
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=bundle, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    build(parser.parse_args().bundle)

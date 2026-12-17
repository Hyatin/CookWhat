"""Generate an installable candidate only from independently supported classes."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from scripts.vision_siglip_expansion import digest, write

BASE = Path("data/staging/vision-1.3.5/bundle")
COMPLEX_FIXTURE = Path("data/staging/vision-complex-regression/fixture.json")
COMPLEX_CHECK = Path("scripts/check_vision_complex_scene.py")
COMPLEX_BASELINE = Path("data/staging/vision-complex-regression/release-1.3.7-pi.json")


def verified_base():
    root = Path("data/staging/vision-300-agile")
    candidates = [BASE, Path("data/staging/vision-237-release/release-bundle"),
                  *root.glob("cycle-*/release-bundle"),
                  *root.glob("cycle-*/existing-head-promotion/release-bundle"),
                  *root.glob("cycle-*/semantic-promotion/release-bundle"),
                  *root.glob("cycle-*/rate-promotion/release-bundle"),
                  *root.glob("cycle-*/unified-release/release-bundle")]
    verified = []
    for candidate in candidates:
        receipt = candidate.parent / "public-browser.json"
        if not receipt.exists():
            continue
        browser = json.loads(receipt.read_text())
        manifest = json.loads((candidate / "acceptance/complex.json").read_text())
        if (browser.get("candidateConfirmation") and
                {row["id"] for row in browser["supported"]} == set(manifest["expectedSupported"])
                and {row["id"] for row in browser.get("experimental", [])} == set(manifest.get("expectedExperimental", []))):
            verified.append((int(manifest["productVersion"].rsplit(".", 1)[-1]), candidate))
    if not verified:
        raise ValueError("No verified public release bundle")
    return max(verified)[1]


def copy_file(source, dest):
    temporary = dest.with_name(dest.name + ".candidate")
    shutil.copyfile(source, temporary)
    temporary.replace(dest)


def text_file(dest, contents):
    temporary = dest.with_name(dest.name + ".candidate")
    temporary.write_text(contents)
    temporary.replace(dest)


def calibrated_weights(work, fit, weights, margins):
    identity = fit["model_sha256"]
    if digest(weights) != identity:
        raise ValueError("Candidate weight digest mismatch")
    if not margins:
        return weights, identity

    import numpy as np

    key = hashlib.sha256(json.dumps(margins, sort_keys=True).encode()).hexdigest()[:10]
    calibrated = work / f"calibrated-{identity[:12]}-{key}.npz"
    with np.load(weights, allow_pickle=False) as archive:
        floors = archive["floors"].copy()
        for label, margin in margins.items():
            floors[fit["classes"].index(label)] += margin
        np.savez(calibrated, vectors=archive["vectors"], floors=floors)
    return calibrated, digest(calibrated)


def prepare_package(cycle, work, assessments, report, *, calibration=None, preview=False, audit_only=False, release_patch=None):
    work.mkdir(parents=True, exist_ok=True)
    base = verified_base()
    acceptance = json.loads((base / "acceptance/complex.json").read_text())
    old_version = acceptance["productVersion"]
    patch = release_patch or max(7, int(old_version.rsplit(".", 1)[-1]) + 1)
    if patch <= int(old_version.rsplit(".", 1)[-1]):
        raise ValueError("Candidate version must follow the production baseline")
    version = f"1.3.{patch}"
    previous = set(acceptance["expectedSupported"])
    browser_path = base.parent / "public-browser.json"
    baseline_browser = json.loads(browser_path.read_text())
    measured_originals = {}
    for batch in baseline_browser.get("outcomes", []):
        if len(batch.get("fixtures", [])) != len(batch.get("photos", [])):
            raise ValueError("Malformed public regression receipt")
        for path, photo in zip(batch["fixtures"], batch["photos"], strict=True):
            if path not in measured_originals:
                measured_originals[path] = {row["id"] for row in photo["candidates"]
                                            if row["tier"] != "experimental"}
    for record in acceptance["originals"]:
        measured = measured_originals.get(record["path"])
        if measured is None or not set(record["expected"]) <= measured <= previous:
            raise ValueError("Public regression receipt does not establish the baseline original")
        record["expected"] = sorted(measured)

    from scripts.stage_siglip_extended_holdout import ROOT, ROSTER

    scenes = {f"scene:{row['id']}": dict(row, local=ROSTER.parent / row["path"], group=row["id"])
              for row in map(json.loads, ROSTER.read_text().splitlines())}
    for location in ("grocery-holdout", "grocery-holdout-plus"):
        directory = ROOT / location
        for row in json.loads((directory / "assets.json").read_text()):
            if row["status"] == "validation_only" and row["annotation_source"].startswith("Grocery Store Dataset"):
                scenes[f"oi:{row['image_id']}"] = dict(row, local=directory / row["path"],
                                                     group=row["source_group_id"], license=row["license_url"])
    from scripts.vision_siglip_cycle import paths

    reviewed = json.loads(Path("data/vision/hybrid/vision300-release-identity-v1.json").read_text())["images"]
    corrections = {}
    independent_assets = dict(scenes)
    for directory in paths(cycle):
        for row in json.loads((directory / "assets.json").read_text()):
            if row["status"] == "validation_only":
                independent_assets[f"oi:{row['image_id']}"] = dict(
                    row, local=directory / row["path"], license=row["license_url"])
            marked = reviewed.get(row["image_id"])
            if not marked or row["status"] != "validation_only":
                continue
            if marked["sha256"] != row["sha256"]:
                raise ValueError(f"Reviewed release photo hash changed: {row['image_id']}")
            key = f"oi:{row['image_id']}"
            corrections[key] = marked["labels"]
            positive = {label for label, item in marked["labels"].items()
                        if item["decision"] == "ingredient_positive" and label in row["positive"]}
            if positive:
                scenes[key] = dict(row, local=directory / row["path"], group=row["source_group_id"],
                                   license=row["license_url"], verified_labels=positive,
                                   fixture_ok=marked.get("fixture_ok", True))
    from scripts.vision_siglip_release_evidence import (
        everyday_priority, experimental_blockers, identities, licensed_caption_supports_ingredient, release_evidence,
    )

    from scripts.vision_siglip_semantic import POLICY as FOOD_STATE_POLICY

    semantic = {}
    for path in sorted(ROOT.glob("cycle-*/semantic-evidence/verified.json")):
        receipt = json.loads(path.read_text())
        if receipt.get("policy") == FOOD_STATE_POLICY:
            semantic.update(receipt["images"])
    inventory, aliases = identities()
    def fungal_identity(key):
        seen = set()
        while key and key not in seen:
            if key == "mushroom":
                return True
            seen.add(key)
            key = inventory.get(key, {}).get("parent_id")
        return False

    from scripts.stage_siglip_extended_holdout import TARGETS
    target_modes = {row["ingredient_id"]: dict(row, fungal_identity=fungal_identity(row["ingredient_id"]))
                    for row in json.loads(TARGETS.read_text())["targets"]}
    from scripts.vision_siglip_calibration import counts, predicted

    calibration = calibration or work / "release-calibration"
    banks = []
    screened = {}
    experimental_banks = {}
    experimental_witness = {}
    selected_votes = {}
    experimental_votes = {}
    class_evidence = {}
    for bank, path in assessments.items():
        path = Path(path)
        outcome = json.loads(path.read_text())
        fit = json.loads((path.parent / "fit.json").read_text())
        if digest(path.parent / "fit.json") != outcome["fit_sha256"]:
            raise ValueError(f"{bank} evaluation references different weights")
        eligible = []
        margins = {}
        trial = calibration / f"{bank}.json"
        trial_info = json.loads(trial.read_text()) if trial.exists() else {}
        trial_rows = None
        for label in fit["classes"]:
            if label in previous:
                continue
            audit, hits = release_evidence(label, outcome, scenes, inventory.get(label, {}),
                                           aliases.get(label, []), corrections=corrections, assets=independent_assets)
            audit["bank"] = bank
            candidate = trial_info.get("classes", {}).get(label, {})
            experimental_trial = None
            standard_candidate = candidate.get("standard", candidate)
            if audit["blockers"]:
                for tier, option in (("standard", standard_candidate), ("experimental", candidate)):
                    if option.get("outcome") != "heldout_improvement":
                        continue
                    if trial_rows is None:
                        trace = Path(trial_info["assessment"])
                        if (digest(trace) != trial_info["assessment_sha256"]
                                or trial_info["fit_sha256"] != outcome["fit_sha256"]):
                            raise ValueError(f"{bank} calibration references different evidence or weights")
                        trial_rows = json.loads(trace.read_text())["rows"]
                    margin = option["margin"]
                    views = option.get("views", 2)
                    heldout = {key: dict(trial_rows[key],
                                corroborated=[label] if predicted(trial_rows[key], label, margin, views) else [])
                               for key in trial_info["heldout_ids"]}
                    evidence = dict(rows=heldout, by_method={"corroborated": {
                        label: counts(heldout.values(), label, margin, views)}})
                    adjusted, adjusted_hits = release_evidence(
                        label, evidence, scenes, inventory.get(label, {}),
                        aliases.get(label, []), corrections=corrections, assets=independent_assets)
                    if tier == "experimental":
                        audit["calibrated_heldout"] = adjusted
                        experimental_trial = (adjusted, heldout, margin, views)
                    else:
                        audit["standard_calibrated_heldout"] = adjusted
                        if not adjusted["blockers"]:
                            audit["blockers"] = []
                            margins[label] = margin
                            hits = adjusted_hits
            def measure_experimental_groups(rows, evidence):
                corroborated_groups = set()
                caption_groups = set()
                hit_groups = set()
                for key, row in rows.items():
                    if label not in row["corroborated"] or label not in row["positive"] or key not in independent_assets:
                        continue
                    asset = independent_assets[key]
                    if corrections.get(key, {}).get(label, {}).get("decision") == "ingredient_absent":
                        continue
                    group = asset["source_group_id"] if "source_group_id" in asset else asset["group"]
                    hit_groups.add(group)
                    if licensed_caption_supports_ingredient(asset, inventory.get(label, {})):
                        caption_groups.add(group)
                    state = semantic.get(asset["sha256"])
                    if state and label in state["labels"] and state["group"] == group:
                        corroborated_groups.add(group)
                evidence["independent_raw_corroboration_groups"] = len(corroborated_groups)
                evidence["independent_caption_groups"] = len(caption_groups)
                evidence["independent_food_context_groups"] = len(corroborated_groups | caption_groups)
                evidence["independent_hit_groups"] = len(hit_groups)
                return experimental_blockers(label, evidence, inventory.get(label, {}), target_modes)

            score_rows = outcome["rows"]
            trial_margin, trial_views = 0, 2
            experimental = measure_experimental_groups(score_rows, audit)
            if experimental and experimental_trial:
                adjusted, adjusted_rows, margin, views = experimental_trial
                adjusted_blockers = measure_experimental_groups(adjusted_rows, adjusted)
                if not adjusted_blockers:
                    experimental = []
                    score_rows, trial_margin, trial_views = adjusted_rows, margin, views
            audit["experimental_blockers"] = experimental
            if not audit["experimental_blockers"]:
                witnesses = [key for key, row in score_rows.items()
                             if key in independent_assets and label in row["positive"]
                             and label in row["corroborated"] and scenes.get(key, {}).get("fixture_ok", True)
                             and corrections.get(key, {}).get(label, {}).get("decision") != "ingredient_absent"]
                if not witnesses:
                    audit["experimental_blockers"].append("no_shareable_release_fixture")
                else:
                    experimental_banks.setdefault(bank, (fit, path.parent / "bulk-heads.npz", {}))[2][label] = trial_margin
                    experimental_votes[bank, label] = trial_views
                    def witness_rank(key):
                        asset = independent_assets[key]
                        hint = semantic.get(asset["sha256"], {})
                        raw = label in hint.get("labels", []) or licensed_caption_supports_ingredient(
                            asset, inventory.get(label, {}))
                        return key not in hits, not raw, key

                    experimental_witness.setdefault(label, min(witnesses, key=witness_rank))
            class_evidence.setdefault(label, []).append(audit)
            if not audit["blockers"] and not any(scenes[key].get("fixture_ok", True) for key in hits):
                audit["blockers"].append("no_shareable_release_fixture")
            if not audit["blockers"] and label not in screened:
                eligible.append(label)
                screened[label] = hits
                if label in margins and standard_candidate.get("views", 2) > 2:
                    selected_votes[label] = standard_candidate["views"]
        if eligible:
            banks.append((fit, path.parent / "bulk-heads.npz", eligible,
                          {key: margins[key] for key in eligible if key in margins}))
    for path in ROOT.glob("*/results/fit.json"):
        if path.parents[1].name == "bulk-01":
            continue
        for label in json.loads(path.read_text())["classes"]:
            if label not in previous and label not in class_evidence:
                class_evidence[label] = [dict(bank=path.parents[1].name, blockers=["assessment_pending"],
                                             known_positive_hits=0, observed_confusers={})]
    grades = {}
    for label, rows in class_evidence.items():
        if label in screened:
            grade = "standard"
        elif any(not row.get("experimental_blockers", ["assessment_pending"]) for row in rows):
            grade = "experimental"
        elif any(row.get("known_positive_hits", 0) >= 2 for row in rows):
            grade = "targeted_evidence_or_calibration"
        else:
            grade = "insufficient_validated_response"
        grades[label] = {"grade": grade, "banks": rows}
    corroboration_routes = {}
    for label, item in target_modes.items():
        identity = inventory.get(label, {})
        grade = grades.get(label, {})
        required = item.get("evidence_requirement") == "ocr_or_gtin_corroboration_required"
        ambiguous = (identity.get("visual_equivalence_group") or identity.get("processing_name_hints")
                     or any(row.get("alias_conflicts") for row in grade.get("banks", [])))
        if not required and (label not in grades or not ambiguous):
            continue
        parent = identity.get("parent_id") or item.get("canonical_parent")
        seen = {label}
        while parent and parent not in previous and parent not in seen:
            seen.add(parent)
            parent = inventory.get(parent, {}).get("parent_id")
        corroboration_routes[label] = dict(
            visual_ancestor=parent if parent in previous else None,
            exact_identity_sources=["reviewed_gtin", "unambiguous_packaging_ocr", "user_confirmation"],
            visual_exact_allowed=not required and grade.get("grade") in {"standard", "experimental"})
    write(work / "corroboration-routes.json", corroboration_routes)
    write(work / "release-class-grades.json", grades)
    write(work / "release-class-evidence.json", class_evidence)
    base_experimental = set(acceptance.get("expectedExperimental", []))
    experimental = set(base_experimental) - set(screened)
    selected_experimental = []
    for bank, (fit, weights, keys) in experimental_banks.items():
        new = sorted(keys.keys() - set(screened) - experimental)
        if new:
            selected_experimental.append((fit, weights, new, {key: keys[key] for key in new if keys[key]},
                                          {key: experimental_votes[bank, key] for key in new
                                           if experimental_votes[bank, key] > 2}))
            experimental.update(new)
    added_experimental = sorted(experimental - base_experimental)
    portfolio = dict(audited_utc=datetime.now(timezone.utc).isoformat(),
                     production_version=old_version, production_standard_classes=len(previous),
                     production_experimental_classes=len(base_experimental),
                     standard_classes=len(previous) + len(screened), experimental_classes=len(experimental),
                     total_recognition_classes=len(previous) + len(screened) + len(experimental),
                     added_standard=sorted(screened), added_experimental=added_experimental,
                     production_changed=False)
    write(work / "release-portfolio.json", portfolio)
    if audit_only:
        return dict(portfolio, outcome="audited")
    if not screened and not added_experimental:
        return dict(outcome="no_independently_supported_increment", assessed_banks=list(assessments),
                    newly_release_ready=0,
                    production_changed=False)
    accepted = sorted(screened)
    visible_classes = previous | set(screened) | experimental
    if len(visible_classes) < 100:
        return dict(portfolio, outcome="accumulating_scope", target_classes=100,
                    newly_release_ready=len(visible_classes - previous - base_experimental))
    alternatives = {}
    for label in added_experimental:
        identity = inventory.get(label, {})
        parent = identity.get("parent_id")
        related = {parent} if parent else set()
        if parent:
            related.update(key for key in visible_classes if inventory.get(key, {}).get("parent_id") == parent)
        for evidence in class_evidence.get(label, []):
            related.update(key for key, n in evidence.get("observed_confusers", {}).items() if n >= 2)
        related = (related & visible_classes) - {label}
        if related:
            alternatives[label] = sorted(related)
    policy_files = ("backend/app/vision/providers/presence_policy.py", "backend/app/vision/runtime.py",
                    "backend/app/vision/jobs.py", "backend/app/web/vision_gateway.py", "backend/app/web/index.html",
                    "backend/app/web/static/app.js", "scripts/verify_vision_mvp_browser.mjs")
    complex_fixture = COMPLEX_FIXTURE.resolve() if COMPLEX_FIXTURE.is_file() else None
    fingerprint = hashlib.sha256(json.dumps([
        version, old_version, digest(base / "SHA256SUMS"), digest(browser_path), sorted(previous), sorted(base_experimental), sorted(screened), selected_votes, alternatives,
        [(fit["model_sha256"], keys, margins) for fit, _, keys, margins in banks],
        [(fit["model_sha256"], keys, margins, votes) for fit, _, keys, margins, votes in selected_experimental],
        [digest(Path(name)) for name in policy_files],
        [digest(complex_fixture), digest(COMPLEX_CHECK), digest(COMPLEX_BASELINE)] if complex_fixture else [],
    ], sort_keys=True).encode()).hexdigest()
    for ready_manifest in ROOT.glob("cycle-*/**/release-bundle/acceptance/delivery-policy.json"):
        frozen = json.loads(ready_manifest.with_name("complex.json").read_text())
        frozen_scope = set(frozen["expectedSupported"]) | set(frozen.get("expectedExperimental", []))
        frozen_delivery = (frozen["productVersion"] == version and len(frozen_scope) >= 100
                           and previous <= set(frozen["expectedSupported"]))
        if frozen_delivery or json.loads(ready_manifest.read_text()).get("fingerprint") == fingerprint:
            return dict(portfolio, outcome="candidate_bundle_reused", version=version,
                        classes=portfolio["standard_classes"], added=accepted, newly_release_ready=0,
                        bundle=str(ready_manifest.parents[1]), frozen_bundle_classes=len(frozen_scope))
    report(phase="packaging_independently_supported_increment", classes=len(screened),
           experimental_classes=len(added_experimental))
    # Keep one immutable candidate per cycle, even while other packages await installation.
    ready = work / "release-bundle"
    bundle = work / "candidate-staging"
    if ready.exists():
        frozen = json.loads((ready / "acceptance/complex.json").read_text())
        frozen_added = sorted(set(frozen["expectedSupported"]) - previous)
        if frozen["productVersion"] != version or not previous <= set(frozen["expectedSupported"]):
            raise ValueError("Existing bundle references a different production baseline")
        return dict(outcome="candidate_bundle_ready", version=version, classes=len(frozen["expectedSupported"]),
                    added=frozen_added, newly_release_ready=len((set(frozen["expectedSupported"]) | set(frozen.get("expectedExperimental", []))) - previous - base_experimental),
                    experimental_classes=len(frozen.get("expectedExperimental", [])),
                    independent_fixtures={key: screened.get(key, []) for key in frozen_added},
                    bundle=str(ready), production_changed=False)
    if not bundle.exists():
        subprocess.run(["cp", "-al", str(base), str(bundle)], check=True)
    policy_file = bundle / "cookwhat/model/beta-review-policy.json"
    config = json.loads((base / "cookwhat/model/beta-review-policy.json").read_text())
    extensions = config.setdefault("prototype_extensions", [])
    for fit, weights, eligible, margins in banks:
        weights, identity = calibrated_weights(work, fit, weights, margins)
        existing = next((entry for entry in extensions if entry["prototype_extension_sha256"] == identity), None)
        if existing:
            existing["prototype_enabled"].extend(eligible)
            continue
        name = f"increment-{identity[:12]}.npz"
        copy_file(weights, policy_file.parent / name)
        extensions.append(dict(prototype_extension=name, prototype_extension_sha256=identity,
                               prototype_classes=fit["classes"], prototype_enabled=eligible,
                               prototype_mode="multilabel"))
    if selected_votes:
        config.setdefault("extension_votes", {}).update(selected_votes)
    if experimental:
        experimental_extensions = config.setdefault("experimental_extensions", [])
        for entry in experimental_extensions:
            entry["prototype_enabled"] = sorted(set(entry["prototype_enabled"]) - set(screened))
        experimental_extensions[:] = [entry for entry in experimental_extensions if entry["prototype_enabled"]]
        for fit, weights, keys, margins, votes in selected_experimental:
            if votes:
                config.setdefault("experimental_votes", {}).update(votes)
            weights, identity = calibrated_weights(work, fit, weights, margins)
            name = f"experiment-{identity[:12]}.npz"
            copy_file(weights, policy_file.parent / name)
            experimental_extensions.append(dict(prototype_extension=name, prototype_extension_sha256=identity,
                                               prototype_classes=fit["classes"], prototype_enabled=keys,
                                               prototype_mode="multilabel"))
    if added_experimental:
        ordered = sorted(experimental, key=lambda key: everyday_priority(target_modes.get(key, {})))
        config["experimental_priority"] = {key: rank for rank, key in enumerate(ordered)}
    if config.get("experimental_extensions") == []:
        config.pop("experimental_extensions")
    if alternatives:
        config.setdefault("candidate_alternatives", {}).update(alternatives)
    write(policy_file, config)
    acceptance.update(productVersion=version, modelVersion=f"siglip2-presence-bulk-v{patch + 1}",
                      preserveBaseline=acceptance["expectedSupported"],
                      expectedSupported=acceptance["expectedSupported"] + accepted,
                      expectedExperimental=sorted(experimental))
    fixtures = []
    notices = []
    for label in accepted[:4]:
        row = next(scenes[key] for key in screened[label] if scenes[key].get("fixture_ok", True))
        source = row["local"]
        name = f"cycle-{row['sha256'][:12]}{source.suffix.lower()}"
        if digest(source) != row["sha256"]:
            raise ValueError("Independent release fixture digest mismatch")
        copy_file(source, bundle / "acceptance" / name)
        fixtures.append(dict(path=name, expected=[label]))
        attribution = "; ".join(str(row[key]) for key in ("creator", "source_url") if row.get(key))
        notices.append(f"{name}: {row['license']}; {attribution}; internal independent test fixture")
    # Keep the existing, human-readable UI confirmation fixture; verify the new
    # identities in their own batch before the established interaction checks.
    acceptance["cycleNovel"] = [*acceptance.get("cycleNovel", []), *fixtures]
    experimental_fixtures = []
    for label in added_experimental:
        key = experimental_witness.get(label)
        if key is None:
            continue
        row = independent_assets[key]
        source = row["local"]
        if digest(source) != row["sha256"]:
            raise ValueError("Experimental fixture digest mismatch")
        name = f"experiment-{row['sha256'][:12]}{source.suffix.lower()}"
        copy_file(source, bundle / "acceptance" / name)
        experimental_fixtures.append(dict(path=name, expected=label))
        attribution = "; ".join(str(row[key]) for key in ("creator", "source_url") if row.get(key))
        notices.append(f"{name}: {row['license']}; {attribution}; internal opt-in test fixture")
    if experimental_fixtures:
        acceptance["experimentalFixture"] = experimental_fixtures[0]
        acceptance["piExperimentalFixtures"] = [*acceptance.get("piExperimentalFixtures", []), *experimental_fixtures]
    write(bundle / "acceptance/complex.json", acceptance)
    write(bundle / "acceptance/delivery-policy.json", {"fingerprint": fingerprint})
    text_file(bundle / "acceptance/NOTICE", (base / "acceptance/NOTICE").read_text()
              + "\n".join(notices) + "\n")
    # Install the opt-in worker, gateway and UI together with their acceptance checks.
    for relative in ("backend/app/vision/providers/presence_policy.py", "backend/app/vision/runtime.py",
                     "backend/app/vision/jobs.py", "backend/app/web/vision_gateway.py", "backend/app/web/index.html",
                     "backend/app/web/static/app.js"):
        copy_file(Path(relative), bundle / "cookwhat" / relative)
    script = Path("scripts/verify_vision_mvp_browser.mjs")
    copy_file(script, bundle / "acceptance" / script.name)
    ui = Path("cookwhat/backend/app/web/static/app.js")
    text_file(bundle / ui, (bundle / ui).read_text().replace("1.3.5", version))
    text_file(bundle / "RELEASE_VERSION", version + "\n")
    files = [Path("RELEASE_VERSION")] + sorted(
        path.relative_to(bundle) for root in ("acceptance", "cookwhat", "mainweb")
        for path in (bundle / root).rglob("*") if path.is_file())
    text_file(bundle / "SHA256SUMS", "".join(f"{digest(bundle / path)}  {path}\n" for path in files))
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=bundle, check=True)
    report(phase="checking_candidate_on_pi", classes=len(previous) + len(screened))
    env = dict(os.environ, PYTHONPATH=f"{bundle.resolve()}/cookwhat:{bundle.resolve()}/cookwhat/runtime",
               COOKWHAT_VISION_MANIFEST=str(policy_file.resolve()),
               OPENBLAS_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    local_script = """
import json
import sys
from pathlib import Path
from time import monotonic
from backend.app.vision.jobs import infer
from backend.app.vision.runtime import load_provider

root = Path(sys.argv[1])
manifest = json.loads((root / "complex.json").read_text())
provider = load_provider()
negative = {"path": manifest["negative"], "expected": []}
prior = set(manifest["preserveBaseline"])
for record in [negative, *manifest["originals"], *manifest["cycleNovel"]]:
    start = monotonic()
    result = infer(provider, (root / record["path"]).read_bytes(), lambda _: None, lambda: False)
    ids = {row["id"] for row in result["candidates"]}
    expected = set(record["expected"])
    print(json.dumps({"photo": Path(record["path"]).name, "found": sorted(ids),
                      "elapsed": round(monotonic() - start, 3)}), flush=True)
    assert ids >= expected
    assert all(row["tier"] != "experimental" for row in result["candidates"])
    if record in manifest["originals"]:
        assert ids & prior == expected
    if record is negative:
        assert not ids
if manifest.get("piExperimentalFixtures"):
    result = infer(provider, (root / negative["path"]).read_bytes(), lambda _: None, lambda: False, experimental=True)
    print(json.dumps({"experimental_negative": result["candidates"]}), flush=True)
    assert not result["candidates"]
for record in manifest.get("piExperimentalFixtures", []):
    result = infer(provider, (root / record["path"]).read_bytes(), lambda _: None, lambda: False, experimental=True)
    candidates = [row["id"] for row in result["candidates"] if row["tier"] == "experimental"]
    print(json.dumps({"experimental": candidates, "expected": record["expected"]}), flush=True)
    assert record["expected"] in candidates and len(candidates) <= 4
"""
    try:
        checked = subprocess.run(["/opt/cookwhat/venv/bin/python", "-u", "-c", local_script,
                                  str((bundle / "acceptance").resolve())],
                                 cwd=bundle / "cookwhat", env=env, capture_output=True, text=True, timeout=155 + 22 * len(acceptance.get("piExperimentalFixtures", [])))
    except subprocess.TimeoutExpired:
        return dict(outcome="pi_regression_timeout", production_changed=False)
    text_file(work / "pi-acceptance.log", checked.stdout + checked.stderr)
    if checked.returncode:
        return dict(outcome="pi_regression_failed", production_changed=False, log=str(work / "pi-acceptance.log"))
    if complex_fixture:
        complex_log = work / "pi-complex-scene.log"
        try:
            checked = subprocess.run(
                ["/opt/cookwhat/venv/bin/python", "-u", str(COMPLEX_CHECK.resolve()), str(complex_fixture),
                 *(["--preserve-baseline", str(COMPLEX_BASELINE.resolve())]
                   if config["regions"] == "detail_grid_interleaved" else [])],
                cwd=bundle / "cookwhat", env=env, capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            return dict(outcome="pi_complex_scene_timeout", production_changed=False)
        text_file(complex_log, checked.stdout + checked.stderr)
        if checked.returncode:
            return dict(outcome="pi_complex_scene_failed", production_changed=False, log=str(complex_log))
    bundle.rename(ready)
    return dict(outcome="candidate_bundle_ready", version=version, classes=len(previous) + len(screened),
                added=accepted, newly_release_ready=len(visible_classes - previous - base_experimental),
                experimental_classes=len(experimental),
                added_experimental=added_experimental, total_recognition_classes=len(previous) + len(screened) + len(experimental),
                independent_fixtures=screened,
                bundle=str(ready), production_changed=False)

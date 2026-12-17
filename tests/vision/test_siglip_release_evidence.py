from scripts.vision_siglip_release_evidence import acquisition_priorities, release_evidence


def test_beta_gate_allows_bounded_misfires_and_rejects_identity_collisions():
    rows = {str(i): {"positive": ["milk"], "corroborated": ["milk"],
                     "complete": False, "known_absent": []}
            for i in range(3)}
    scenes = {str(i): {"group": i} for i in range(2)}
    evidence = {"rows": rows, "by_method": {"corroborated": {
        "milk": {"positive": 34, "hit": 29, "verified_absent": 36, "false_accept": 4}}}}
    audit, _ = release_evidence("milk", evidence, scenes, {"names": {}}, [])
    assert audit["blockers"] == []
    audit, _ = release_evidence("milk", evidence, scenes, {"names": {}}, ["whole_milk"])
    assert "identity_ambiguity" in audit["blockers"]


def test_review_corrects_product_state_without_changing_original_labels():
    rows = {"live": {"positive": ["fish"], "corroborated": ["fish"],
                     "complete": False, "known_absent": []}}
    evidence = {"rows": rows, "by_method": {"corroborated": {
        "fish": {"positive": 1, "hit": 1, "verified_absent": 12, "false_accept": 0}}}}
    audit, _ = release_evidence("fish", evidence, {}, {"names": {}}, [],
                                corrections={"live": {"fish": {"decision": "ingredient_absent"}}})
    assert audit["known_positive_hits"] == 0
    assert audit["known_false_accepts"] == 1
    assert rows["live"]["positive"] == ["fish"]


def test_acquisition_prioritizes_existing_hits_and_known_confusers():
    positive, negative = acquisition_priorities({"lime": [
        {"known_positive_hits": 7, "observed_confusers": {"tomato": 5},
         "blockers": ["excess_false_accept"], "explicit_negative": 0}],
        "pumpkin": [{"known_positive_hits": 20, "observed_confusers": {},
                     "blockers": ["insufficient_independent_positive"], "explicit_negative": 20}]})
    assert positive == {"pumpkin": 3}
    assert negative == {"lime": {"priority": 3, "confusers": ["tomato"]}}


def test_experimental_admission_requires_product_evidence_for_fungi():
    from scripts.vision_siglip_release_evidence import experimental_blockers

    summary = {"known_positive_hits": 11, "independent_positive": 15, "verified_negative": 32,
               "known_false_accepts": 2, "nonfood_false_accepts": 0, "alias_conflicts": [],
               "exact_scene_groups": 0, "independent_hit_groups": 2}
    item = {"mode": "direct_visual_candidate"}
    assert experimental_blockers("fungus", summary, dict(item, parent_id="mushroom"), {}) == [
        "experimental_food_state"]
    assert experimental_blockers("cabbage", summary, item, {"cabbage": {"family": "vegetable"}}) == []


def test_food_caption_support_rejects_live_animals_and_nearby_words():
    from scripts.vision_siglip_release_evidence import licensed_caption_supports_ingredient

    item = {"names": {"en": [{"name": "clam"}]}}
    assert licensed_caption_supports_ingredient({"title": "Fresh clams at a market"}, item)
    assert not licensed_caption_supports_ingredient({"title": "Live aquarium clam at the market"}, item)
    assert not licensed_caption_supports_ingredient({"title": "Fresh seafood clammy weather"}, item)


def test_calibrated_view_requirement_accepts_new_traces_and_legacy_receipts():
    from scripts.vision_siglip_calibration import predicted

    row = {"trial_view_margins": {"lime": [.10, .08, .03, .01]}}
    assert predicted(row, "lime", .02, 3)
    assert not predicted(row, "lime", .02, 4)
    legacy = {"trial_second_view_margin": {"lime": .04}}
    assert predicted(legacy, "lime", .02)
    assert not predicted(legacy, "lime", .02, 3)


def test_beta_rate_gate_does_not_tighten_when_photo_count_increases():
    from scripts.vision_siglip_release_evidence import beta_rate_blockers, group_rate

    def rates(scale):
        negatives = {index: [index % 10 == 0] for index in range(20 * scale)}
        positives = {index: [index % 4 != 0] for index in range(20 * scale)}
        precision = {index: [index % 12 != 0] for index in range(24 * scale)}
        return {"recall": group_rate(positives), "negative_rate": group_rate(negatives),
                "explicit_negative_rate": group_rate(negatives), "verified_precision": group_rate(precision)}

    assert beta_rate_blockers(rates(1)) == beta_rate_blockers(rates(10)) == []
    assert group_rate({"one-camera": [True] * 100, "another": [False]}) == {
        "rate": .5, "groups": 2, "samples": 101}

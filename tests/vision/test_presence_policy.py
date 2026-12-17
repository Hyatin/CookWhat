import numpy as np
from PIL import Image

from backend.app.vision.providers.presence_policy import PresencePolicy, normalized_scorer, regional_boxes, regions
from backend.app.vision.runtime import combine_prototypes, prototype_scorer


class Embedding:
    def __init__(self, scores):
        self.scores = iter(scores)
        self.calls = 0

    def embedding(self, image):
        self.calls += 1
        return np.asarray(next(self.scores), dtype=float)


def policy(embedding, strategy="quadrants"):
    return PresencePolicy(embedding, lambda group: group, ["eggplant", "carrot"], {
        "regions": strategy, "budget_seconds": 4.8, "region_seconds": 1.1,
        "high": [1, 1], "review": [.5, .5], "regional_review": [.7, .7],
    })


def test_primary_evidence_skips_regions_and_preserves_tiers():
    embedding = Embedding([[.6, 1.2]])
    phases = []
    result = policy(embedding).recognize_with_progress(Image.new("RGB", (256, 256)), phases.append, lambda: False)
    assert result == [{"id": "eggplant", "tier": "review"}, {"id": "carrot", "tier": "high"}]
    assert embedding.calls == 1
    assert phases == []


def test_regional_pass_deduplicates_and_can_reject():
    phases = []
    embedding = Embedding([[0, 0], [.2, 0], [.8, 0], [.9, .2], [0, .6]])
    result = policy(embedding).recognize_with_progress(Image.new("RGB", (256, 256)), phases.append, lambda: False)
    assert result == [{"id": "eggplant", "tier": "review"}]
    assert embedding.calls == 5
    assert phases == ["regional"]
    empty = Embedding([[0, 0]] * 5)
    assert policy(empty).recognize_with_progress(Image.new("RGB", (256, 256)), phases.append, lambda: False) == []


def test_cancellation_prevents_starting_another_crop():
    embedding = Embedding([[0, 0], [1, 0], [1, 0]])
    policy(embedding).recognize_with_progress(Image.new("RGB", (256, 256)), lambda _: None,
                                              lambda: embedding.calls >= 2)
    assert embedding.calls == 2


def test_grid_adds_missing_candidates_without_downgrading_whole_photo_matches():
    embedding = Embedding([[1.2, 0], [.8, .9]] + [[0, 0]] * 8)
    phases = []
    result = policy(embedding, "grid").recognize_with_progress(
        Image.new("RGB", (256, 256)), phases.append, lambda: False
    )
    assert result == [{"id": "eggplant", "tier": "high"}, {"id": "carrot", "tier": "review"}]
    assert phases == ["regional"]
    assert embedding.calls == 10


def test_detail_grid_keeps_coarse_coverage_and_recognizes_smaller_views():
    with Image.new("RGB", (400, 400)) as image:
        views = list(regions(image, "detail_grid"))
        try:
            assert [view.size for view in views] == [(152, 152)] * 9 + [(84, 84)] * 13
            embedding = Embedding([[0, 0]] * 10 + [[0, .9]] + [[0, 0]] * 12)
            result = policy(embedding, "detail_grid").recognize_with_progress(
                image, lambda _: None, lambda: False
            )
            assert result == [{"id": "carrot", "tier": "review"}]
            assert embedding.calls == 23
        finally:
            for view in views:
                view.close()


def test_interleaving_keeps_every_region_and_moves_fine_coverage_earlier():
    legacy = list(regional_boxes("detail_grid"))
    interleaved = list(regional_boxes("detail_grid_interleaved"))
    assert sorted(legacy) == sorted(interleaved)
    assert interleaved.index(legacy[18]) < legacy.index(legacy[18])
    assert interleaved[:3] == [legacy[0], legacy[9], legacy[10]]


def test_additive_prototypes_preserve_the_base_tier_and_deduplicate():
    embedding = Embedding([[1.2, 0]] + [[0, 0]] * 9)
    instance = policy(embedding, "grid")
    instance.extension = lambda _: "cauliflower"
    with Image.new("RGB", (256, 256)) as image:
        result = instance.recognize_with_progress(image, lambda _: None, lambda: False)
    assert result == [{"id": "eggplant", "tier": "high"}, {"id": "cauliflower", "tier": "review"}]
    assert embedding.calls == 10


def test_unpublished_prototypes_compete_without_becoming_candidates(tmp_path):
    artifact = tmp_path / "prototypes.npz"
    vectors = np.eye(3, 768, dtype=np.float32)
    np.savez(artifact, vectors=vectors, floors=np.array([.5, .5, .5]))
    score = prototype_scorer(artifact, {
        "prototype_classes": ["cauliflower", "egg", "spinach"],
        "prototype_enabled": ["cauliflower"],
    }, ["tomato"])
    assert score(vectors[0]) == "cauliflower"
    assert score(vectors[1] + vectors[0] * .7) is None
    assert score(vectors[0] + vectors[1] * .98) is None


def test_bulk_heads_can_return_multiple_calibrated_classes(tmp_path):
    artifact = tmp_path / "bulk.npz"
    vectors = np.eye(3, 768, dtype=np.float32)
    np.savez(artifact, vectors=vectors, floors=np.array([.5, .5, .5]))
    score = prototype_scorer(artifact, {
        "prototype_classes": ["apple", "egg", "spinach"],
        "prototype_enabled": ["apple", "egg"],
        "prototype_mode": "multilabel",
    }, ["tomato"])
    assert score(vectors[0] * .71 + vectors[1] * .70) == ("apple", "egg")
    assert score(vectors[0] * .71 + vectors[2]) == ()


def test_fusion_runs_all_heads_on_one_feature():
    scores = (lambda feature: feature, lambda feature: feature + 1, lambda feature: feature - 1)
    offsets, spreads = np.zeros((3, 2)), np.ones((3, 2))
    scorer = normalized_scorer(scores, "fusion", (offsets, spreads))
    np.testing.assert_array_equal(scorer(np.array([1., 2.])), [1., 2.])


def test_incremental_bank_preserves_votes_from_incumbent_bank():
    bank = combine_prototypes([lambda _: ("cauliflower",), lambda _: ("broccoli", "banana")])
    assert bank(np.zeros(768)) == ("cauliflower", "broccoli", "banana")
    assert combine_prototypes([]) is None


def test_additive_vote_calibration_preserves_other_class_thresholds():
    instance = policy(Embedding([[0, 0]]))
    instance.extension_min_votes = 2
    instance.extension_votes = {"orange": 5}
    assert instance.extension_candidates({"cauliflower": 2, "orange": 4}) == [
        {"id": "cauliflower", "tier": "review"}
    ]
    assert instance.extension_candidates({"orange": 5}) == [{"id": "orange", "tier": "review"}]


def test_experimental_candidates_are_opt_in_ranked_and_capped():
    def recognize(opted_in):
        embedding = Embedding([[1.2, 0]] + [[0, 0]] * 9)
        instance = policy(embedding, "grid")
        instance.extension = lambda _: "reliable"
        instance.experimental_extension = lambda _: ("reliable", "f", "e", "d", "c", "b", "a")
        with Image.new("RGB", (256, 256)) as image:
            return instance.recognize_with_progress(image, lambda _: None, lambda: False,
                                                    experimental=opted_in)

    standard = recognize(False)
    assert standard == [{"id": "eggplant", "tier": "high"}, {"id": "reliable", "tier": "review"}]
    expanded = recognize(True)
    assert expanded[:2] == standard
    assert expanded[2:] == [{"id": key, "tier": "experimental"} for key in ("a", "b", "c", "d")]


def test_multilabel_bank_can_keep_an_existing_single_head(tmp_path):
    artifact = tmp_path / "increment.npz"
    vector = np.eye(1, 768, dtype=np.float32)
    np.savez(artifact, vectors=vector, floors=np.array([.5]))
    score = prototype_scorer(artifact, {"prototype_classes": ["caraway_seeds"],
                                      "prototype_enabled": ["caraway_seeds"], "prototype_mode": "multilabel"}, set())
    assert score(vector[0]) == ("caraway_seeds",)
    assert score(-vector[0]) == ()


def test_experimental_alternatives_only_reference_visible_candidates():
    embedding = Embedding([[1.2, 0]] + [[0, 0]] * 9)
    instance = policy(embedding, "grid")
    instance.experimental_extension = lambda _: ("crab", "shrimp")
    instance.candidate_alternatives = {"crab": ["shrimp", "clam"]}
    with Image.new("RGB", (256, 256)) as image:
        result = instance.recognize_with_progress(image, lambda _: None, lambda: False, experimental=True)
    assert result[1] == {"id": "crab", "tier": "experimental", "alternatives": ["shrimp"]}


def test_offset_grid_keeps_original_views_and_adds_coverage_early():
    original = list(regional_boxes("detail_grid_interleaved"))
    offset = list(regional_boxes("detail_grid_offset"))
    assert [box for box in offset if box in original] == original
    added = [box for box in offset if box not in original]
    assert len(added) == 8
    assert all(offset.index(box) < 24 for box in added)
    assert all(0 <= left < right <= scale and 0 <= top < bottom <= scale
               for left, top, right, bottom, scale in added)


def test_experimental_rank_uses_threshold_support_and_common_priority():
    embedding = Embedding([[1.2, 0]] + [[0, 0]] * 9)
    instance = policy(embedding, "grid")
    instance.experimental_priority = {"common": 0, "rare": 1, "strict": 2}
    instance.experimental_votes = {"strict": 4}
    instance.experimental_extension = lambda _: ("rare", "strict", "common")
    with Image.new("RGB", (256, 256)) as image:
        result = instance.recognize_with_progress(image, lambda _: None, lambda: False, experimental=True)
    assert result[0] == {"id": "eggplant", "tier": "high"}
    assert [row["id"] for row in result[1:]] == ["common", "rare", "strict"]


def test_ranked_beta_uses_all_head_rows_and_shared_rejection(tmp_path):
    import numpy as np
    from backend.app.vision.runtime import prototype_scorer

    weights = tmp_path / "ranked.npz"
    vectors = np.eye(3, 768, dtype=np.float32)[:2]
    np.savez(weights, vectors=vectors, floors=np.array([.50, .55]))
    distractor = np.eye(3, 768, dtype=np.float32)[2:]
    score = prototype_scorer(weights, dict(
        prototype_classes=["tofu", "edamame"], prototype_enabled=["tofu", "edamame"],
        prototype_mode="ranked", prototype_distractor_margin=0, prototype_minimum_similarity=.77,
    ), set(), reject_vectors=distractor)
    assert score.scored_classes == ("tofu", "edamame")
    assert set(score(vectors[0])) == {"tofu"}
    assert set(score(vectors[1])) == {"edamame"}
    assert not score(distractor[0])

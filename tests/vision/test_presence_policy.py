import numpy as np
from PIL import Image

from backend.app.vision.providers.presence_policy import PresencePolicy, normalized_scorer


class Embedding:
    def __init__(self, scores):
        self.scores = iter(scores)
        self.calls = 0

    def embedding(self, image):
        self.calls += 1
        return np.asarray(next(self.scores), dtype=float)


def policy(embedding):
    return PresencePolicy(embedding, lambda group: group, ["eggplant", "carrot"], {
        "regions": "quadrants", "budget_seconds": 4.8, "region_seconds": 1.1,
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


def test_fusion_runs_all_heads_on_one_feature():
    scores = (lambda feature: feature, lambda feature: feature + 1, lambda feature: feature - 1)
    offsets, spreads = np.zeros((3, 2)), np.ones((3, 2))
    scorer = normalized_scorer(scores, "fusion", (offsets, spreads))
    np.testing.assert_array_equal(scorer(np.array([1., 2.])), [1., 2.])

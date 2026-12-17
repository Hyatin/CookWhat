import numpy as np
import pytest

from backend.app.vision.providers.presence_head import PresenceHead


def test_linear_and_mlp_logits(tmp_path):
    path = tmp_path / "weights.npz"
    features = np.arange(768, dtype=np.float32)
    weight = np.eye(2, 768, dtype=np.float32)
    bias = np.array([-.5, .5], dtype=np.float32)
    np.savez(path, weight=weight, bias=bias)
    np.testing.assert_array_equal(PresenceHead(path, 2).scores(features), [-.5, 1.5])
    np.savez(path, weight=np.eye(2, dtype=np.float32), bias=bias,
             hidden_weight=-weight, hidden_bias=np.ones(2, dtype=np.float32))
    np.testing.assert_array_equal(PresenceHead(path, 2).scores(features), [.5, .5])


def test_nonfinite_artifact_rejected(tmp_path):
    path = tmp_path / "bad.npz"
    np.savez(path, weight=np.zeros((1, 768), dtype=np.float32), bias=np.array([np.nan], dtype=np.float32))
    with pytest.raises(ValueError, match="Invalid presence head weights"):
        PresenceHead(path, 1)

"""NumPy inference for a frozen-encoder linear or one-hidden-layer head."""
import numpy as np


class PresenceHead:
    def __init__(self, path, size):
        with np.load(path, allow_pickle=False) as archive:
            arrays = {key: archive[key] for key in archive.files}

        self.hidden = None
        width = 768
        if set(arrays) == {"weight", "bias", "hidden_weight", "hidden_bias"}:
            bias = arrays["hidden_bias"]
            if bias.ndim != 1 or not 1 <= bias.size <= 256:
                raise ValueError("Invalid hidden width")
            width = bias.size
            self.hidden = self._layer(arrays, "hidden_", 768, width)
        elif set(arrays) != {"weight", "bias"}:
            raise ValueError("Invalid presence head fields")
        self.output = self._layer(arrays, "", width, size)

    @staticmethod
    def _layer(arrays, prefix, inputs, outputs):
        weight, bias = (arrays[prefix + key] for key in ("weight", "bias"))
        if (weight.shape != (outputs, inputs) or bias.shape != (outputs,)
                or any(a.dtype != np.float32 or not np.isfinite(a).all() for a in (weight, bias))):
            raise ValueError("Invalid presence head weights")
        return weight, bias

    def scores(self, features):
        if self.hidden is not None:
            weight, bias = self.hidden
            features = np.maximum(0, features @ weight.T + bias)
        weight, bias = self.output
        return features @ weight.T + bias

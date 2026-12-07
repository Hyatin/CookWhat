"""Offline SigLIP2 presence scoring with precomputed canonical prompt vectors."""
from pathlib import Path

import numpy as np
from PIL import Image


def session(path: Path, threads: int, providers=("CPUExecutionProvider",)):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=options, providers=list(providers))


def unit_vectors(features):
    return features / np.linalg.norm(features, axis=1, keepdims=True)


def encode_prompts(model, tokenizer_path, prompts):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_padding(length=64, pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    tokenizer.enable_truncation(max_length=64)
    ids = np.asarray([item.ids for item in tokenizer.encode_batch(prompts)], dtype=np.int64)
    batches = [
        model.run(["pooler_output"], {"input_ids": ids[start:start + 8]})[0]
        for start in range(0, len(ids), 8)
    ]
    return unit_vectors(np.concatenate(batches))


class SiglipVision:
    def __init__(self, path, vectors=None, threads=2, providers=("CPUExecutionProvider",)):
        self.model = session(path, threads, providers)
        self.vectors = vectors

    def embedding(self, image):
        pixels = np.asarray(image.resize((224, 224), Image.Resampling.BICUBIC), dtype=np.float32)
        pixels = (pixels / 127.5 - 1).transpose(2, 0, 1)[None]
        features = self.model.run(["pooler_output"], {"pixel_values": pixels})[0]
        return unit_vectors(features)[0]

    def scores(self, image):
        return self.embedding(image) @ self.vectors.T

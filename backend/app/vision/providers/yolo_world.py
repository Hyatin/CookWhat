"""Experimental CPU adapter for the official YOLO-World ONNX export with NMS."""
import hashlib
import json
import math
from pathlib import Path
import time

from backend.app.vision.preprocessing import load_and_preprocess
from backend.app.vision.schemas import BBox, Detection, IngredientCandidate, RecognitionResult


class YoloWorldRecognizer:
    model_id = "yolo-world-v2-s-onnx-experimental"
    outputs = ["num_dets", "labels", "scores", "boxes"]

    def __init__(self, model: Path, prompts: Path, threads: int = 2, threshold: float = .25):
        import onnxruntime as ort

        prompt_bytes = prompts.read_bytes()
        manifest = json.loads(model.with_suffix(".json").read_text())
        with model.open("rb") as stream:
            model_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        if (manifest["prompts_sha256"] != hashlib.sha256(prompt_bytes).hexdigest()
                or manifest["model_sha256"] != model_sha):
            raise ValueError("Model or ordered prompts hash mismatch")
        vocabulary = json.loads(prompt_bytes)
        self.classes = list(vocabulary)
        self.threshold = threshold
        if manifest.get("ordered_class_ids", self.classes) != self.classes:
            raise ValueError("Ordered class IDs mismatch")
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        if (len(inputs) != 1 or inputs[0].name != "images" or inputs[0].type != "tensor(float)"
                or inputs[0].shape != [1, 3, 640, 640]
                or {output.name for output in self.session.get_outputs()} != set(self.outputs)):
            raise ValueError("Expected the official 640px FP32 export with NMS")

    def recognize(self, image_path: Path) -> RecognitionResult:
        import numpy as np
        from PIL import Image

        start = time.perf_counter()
        image = load_and_preprocess(image_path)
        width, height = image.size
        size = max(width, height)
        left, top = (size-width)//2, (size-height)//2
        padded = Image.new("RGB", (size, size))
        padded.paste(image, (left, top))
        tensor = np.ascontiguousarray(
            np.asarray(padded.resize((640, 640), Image.Resampling.BILINEAR), dtype=np.float32)
            .transpose(2, 0, 1)[None] / 255)
        count, labels, scores, boxes = self.session.run(self.outputs, {"images": tensor})
        detections = self.decode(int(count.reshape(-1)[0]), labels[0], scores[0], boxes[0],
                                 width, height, size, left, top)
        detections = [d for d in detections if d.candidates[0].confidence >= self.threshold]
        return RecognitionResult(detections, (time.perf_counter()-start)*1000, self.model_id)

    def decode(self, count, labels, scores, boxes, width, height, size, left, top):
        def normalize(coord, offset, dimension):
            return min(1., max(0., (float(coord)*size/640-offset)/dimension))
        detections = []
        for label, score, coords in zip(labels[:count], scores[:count], boxes[:count]):
            if not (0 <= int(label) < len(self.classes) and 0 <= score <= 1
                    and all(map(math.isfinite, coords))):
                continue
            x1,y1,x2,y2 = coords
            bbox = BBox(normalize(x1,left,width), normalize(y1,top,height),
                        normalize(x2,left,width), normalize(y2,top,height))
            if bbox.is_valid():
                detections.append(Detection(bbox, [IngredientCandidate(self.classes[int(label)], float(score))]))
        return detections

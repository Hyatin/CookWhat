"""Private whole-photo detector adapter with explicit per-class abstention."""
import hashlib
import math
from pathlib import Path

from ..hybrid import Evidence
from ..schemas import BBox


class FoodStudent:
    def __init__(self, model_dir, thresholds, weights_sha256, allowed_classes, threads=2):
        import torch
        from transformers import AutoImageProcessor, AutoModelForObjectDetection

        model_dir = Path(model_dir)
        with (model_dir / "model.safetensors").open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != weights_sha256:
                raise ValueError("Student weights hash mismatch")
        if not thresholds or not set(thresholds) <= set(allowed_classes) or any(
                value is not None and (not math.isfinite(value) or not 0 < value <= 1)
                for value in thresholds.values()):
            raise ValueError("Invalid student class threshold configuration")
        torch.set_num_threads(threads)
        self.torch = torch
        self.processor = AutoImageProcessor.from_pretrained(model_dir, local_files_only=True)
        self.model = AutoModelForObjectDetection.from_pretrained(model_dir, local_files_only=True).eval()
        self.labels = self.model.config.id2label
        if not set(thresholds) <= set(self.labels.values()):
            raise ValueError("Thresholds reference untrained labels")
        self.thresholds = thresholds

    def __call__(self, image):
        width, height = image.size
        with self.torch.inference_mode():
            inputs = self.processor(images=image, return_tensors="pt")
            prediction = self.model(**inputs)
            floor = min((v for v in self.thresholds.values() if v is not None), default=1)
            detections = self.processor.post_process_object_detection(
                prediction, threshold=floor, target_sizes=[(height, width)]
            )[0]
        evidence = []
        for label, score, raw_box in zip(detections["labels"], detections["scores"], detections["boxes"], strict=True):
            ingredient = self.labels[int(label)]
            threshold = self.thresholds.get(ingredient)
            score = float(score)
            if threshold is None or not math.isfinite(score) or score < threshold:
                continue
            x1, y1, x2, y2 = raw_box.tolist()
            if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
                continue
            box = BBox(*(min(1.0, max(0.0, x)) for x in (x1/width,y1/height,x2/width,y2/height)))
            if box.is_valid():
                evidence.append(Evidence(ingredient, "student", score, box))
        return evidence

"""Private whole-photo detector adapter with explicit per-class abstention."""
import hashlib
import math
from pathlib import Path

from ..hybrid import Evidence
from ..schemas import BBox


class FoodStudent:
    def __init__(self, model_dir, thresholds, weights_sha256, allowed_classes, threads=2, *, margin=0.0, max_ingredients=6):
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
        if sorted(self.labels) != list(range(len(self.labels))) or len(set(self.labels.values())) != len(self.labels):
            raise ValueError("Student class IDs must be contiguous and canonical IDs unique")
        if not set(thresholds) <= set(self.labels.values()):
            raise ValueError("Thresholds reference untrained labels")
        if not math.isfinite(margin) or not 0 <= margin <= 1 or not 1 <= max_ingredients <= 12:
            raise ValueError("Invalid student candidate limits")
        self.thresholds = thresholds
        self.margin = margin
        self.max_ingredients = max_ingredients

    def __call__(self, image):
        with self.torch.inference_mode():
            inputs = self.processor(images=image, return_tensors="pt")
            prediction = self.model(**inputs)
            # A large sigmoid score alone is weak for partially labeled training.
            # Compare the strongest two labels for the same query before emitting it.
            scores = prediction.logits[0].sigmoid()
            if self.model.config.model_type == "dfine" and scores.shape[-1] != len(self.labels):
                raise ValueError("D-FINE output width differs from configured class IDs")
            values, labels = scores.topk(min(2, scores.shape[1]), dim=1)
            raw = prediction.pred_boxes[0]
        best = {}
        for indices, confidence, normalized_box in zip(labels, values, raw, strict=True):
            ingredient = self.labels[int(indices[0])]
            threshold = self.thresholds.get(ingredient)
            score = float(confidence[0])
            runner_up = float(confidence[1]) if confidence.numel()>1 else 0.0
            if (threshold is None or not math.isfinite(score) or score < threshold
                    or score-runner_up < self.margin):
                continue
            cx,cy,w,h=normalized_box.tolist()
            raw_box=(cx-w/2,cy-h/2,cx+w/2,cy+h/2)
            x1, y1, x2, y2 = raw_box
            if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
                continue
            box = BBox(*(min(1.0, max(0.0, x)) for x in (x1,y1,x2,y2)))
            if box.is_valid() and (ingredient not in best or score>best[ingredient].score):
                best[ingredient]=Evidence(ingredient,"student",score,box)
        return sorted(best.values(),key=lambda entry:(-entry.score,entry.ingredient_id))[:self.max_ingredients]

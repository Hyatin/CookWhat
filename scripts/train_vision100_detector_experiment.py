"""Whole-photo transfer experiment with incomplete positive box annotations."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageOps
from scipy.optimize import linear_sum_assignment
import torch
from torch.nn import functional as F
from transformers import AutoImageProcessor, AutoModelForObjectDetection

from scripts.vision_partial_query_loss import partial_query_classification


def fixture(manifest):
    rows = json.loads(manifest.read_text())
    for row in rows:
        path = manifest.parent / row["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"Image changed: {path}")
    partitions = {key: [r for r in rows if r["split"] == key] for key in ("train", "dev")}
    for field in ("sha256", "group", "id"):
        if {r[field] for r in partitions["train"]} & {r[field] for r in partitions["dev"]}:
            raise ValueError(f"Split overlap: {field}")
    if not all(partitions.values()):
        raise ValueError("Both splits require verified boxes")
    return partitions


def example(model, processor, root, row, labels, device):
    with Image.open(root / row["path"]) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
    if image.size != tuple(row["size"]):
        raise ValueError(f"Annotation orientation/dimensions mismatch: {row['id']}")
    inputs = processor(images=image, return_tensors="pt").to(device)
    prediction = model(**inputs)
    if model.config.model_type == "dfine" and prediction.logits.shape[-1] != len(labels):
        raise ValueError("D-FINE classifier width differs from the canonical training vocabulary")
    logits = prediction.logits[..., :len(labels)]
    boxes = prediction.pred_boxes[0].float()
    w, h = image.size
    target = torch.tensor([[(x+bw/2)/w, (y+bh/2)/h, bw/w, bh/h]
                           for x, y, bw, bh in (a["bbox"] for a in row["boxes"])], device=device).reshape(-1,4)
    classes = torch.tensor([labels[a["ingredient_id"]] for a in row["boxes"]], device=device,dtype=torch.long)
    return logits, boxes, target, classes


def matched_hard_negatives(logits, labels):
    """Suppress wrong identities on assigned object queries, leaving unknown queries alone."""
    valid = torch.arange(logits.shape[1], device=logits.device)[None, :] != labels[:, None]
    alternatives = logits.masked_fill(~valid, -torch.inf)
    return F.softplus(alternatives.topk(min(5, logits.shape[1]-1), dim=1).values).mean()


def pairwise_generalized_iou(predicted, target):
    """Compare normalized cxcywh boxes in matching and aligned-box loss."""
    first_min = predicted[:, None, :2] - predicted[:, None, 2:] / 2
    first_max = predicted[:, None, :2] + predicted[:, None, 2:] / 2
    second_min = target[None, :, :2] - target[None, :, 2:] / 2
    second_max = target[None, :, :2] + target[None, :, 2:] / 2
    intersection = (torch.minimum(first_max, second_max) -
                    torch.maximum(first_min, second_min)).clamp_min(0).prod(-1)
    union = predicted[:, None, 2:].prod(-1) + target[None, :, 2:].prod(-1) - intersection
    enclosure = (torch.maximum(first_max, second_max) -
                 torch.minimum(first_min, second_min)).prod(-1).clamp_min(1e-8)
    return intersection / union.clamp_min(1e-8) - (enclosure - union) / enclosure


def train(args):
    torch.manual_seed(20261208)
    splits = fixture(args.manifest)
    if args.gold_only:
        splits["train"] = [r for r in splits["train"] if r["grade"] == "Gold"]
    for row in splits["train"]:
        if (row.get("exhaustive_for_experiment_vocabulary") or row.get("verified_absent")) and not row.get("absence_review_evidence"):
            raise ValueError(f"{row['id']}: background supervision requires an evidence reference")
        if not row["boxes"] and not (row.get("exhaustive_for_experiment_vocabulary") or row.get("verified_absent")):
            raise ValueError(f"{row['id']}: empty positives without verified absence")
    labels = {key: i for i, key in enumerate(sorted({a["ingredient_id"] for r in splits["train"] for a in r["boxes"]}))}
    args.output.mkdir(parents=True, exist_ok=True)
    metadata_path = args.output / "experiment.json"
    saved_metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else None
    repair_loss = args.repair_loss
    if repair_loss is None:
        # A legacy checkpoint keeps its original objective. A new experiment
        # uses the corrected loss unless the frozen control explicitly asks otherwise.
        repair_loss = saved_metadata.get("categorical_supervision") if saved_metadata is not None else "all-matches"
    elif repair_loss == "legacy":
        repair_loss = None
    metadata = {"classes": labels, "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
                "weights": str(args.weights), "gold_only": args.gold_only, "epochs": args.epochs,
                "balanced": args.balanced, "supervision_policy": "explicit-absence-v1"}
    if args.matched_negatives:
        metadata["supervision_policy"] = "explicit-absence-and-matched-negatives-v2"
    if repair_loss:
        metadata["normalization_policy"] = "imagewise-positive-and-negative-v1"
        metadata["categorical_supervision"] = repair_loss
    if saved_metadata is not None and saved_metadata != metadata:
        raise ValueError("Existing checkpoint belongs to a different experiment")
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2))
    processor = AutoImageProcessor.from_pretrained(args.weights, local_files_only=True)
    model = AutoModelForObjectDetection.from_pretrained(args.weights, local_files_only=True,
        id2label={i: label for label, i in labels.items()}, label2id=labels,
        ignore_mismatched_sizes=True).to(args.device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-5)
    checkpoint = args.output / "last.pt"
    start = 0
    if checkpoint.exists():
        state = torch.load(checkpoint, map_location=args.device, weights_only=True)
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        start = state["epoch"]
    image_classes = [{a["ingredient_id"] for a in row["boxes"]} for row in splits["train"]]
    frequencies = Counter(label for group in image_classes for label in group)
    negative_count = sum(not group for group in image_classes)
    negative_weight = (len(frequencies) / 8) / max(1, negative_count)
    weights = torch.tensor([
        max((1 / frequencies[label] for label in group), default=negative_weight)
        for group in image_classes
    ])
    for epoch in range(start, args.epochs):
        model.train()
        rng = torch.Generator().manual_seed(epoch+42)
        order = (torch.multinomial(weights, len(weights), replacement=True, generator=rng)
                 if args.balanced else torch.randperm(len(weights), generator=rng))
        total = 0.0
        for step,index in enumerate(order,1):
            row = splits["train"][int(index)]
            optimizer.zero_grad(set_to_none=True)
            logits, boxes, target, classes = example(model, processor, args.manifest.parent, row, labels, args.device)
            cost = 5 * torch.cdist(boxes.detach(), target, p=1) - logits[0].detach().sigmoid()[:, classes]
            if repair_loss == "geometry-matches" and target.numel():
                cost = cost - 2 * pairwise_generalized_iou(boxes.detach(), target)
            query, matched = linear_sum_assignment(cost.cpu().numpy())
            q = torch.as_tensor(query, device=args.device)
            m = torch.as_tensor(matched, device=args.device)
            assignment = torch.full(logits.shape[:2], -1, device=args.device, dtype=torch.long)
            assignment[0, q] = classes[m]
            absent = torch.zeros((1, len(labels)), dtype=torch.bool, device=args.device)
            for label in row.get("verified_absent", ()):
                if label in labels:
                    absent[0, labels[label]] = True
            complete = torch.tensor([row.get("exhaustive_for_experiment_vocabulary") is True], device=args.device)
            loss = partial_query_classification(
                logits, assignment, absent, complete, separate_normalization=bool(repair_loss)
            )
            if q.numel():
                loss = loss + 5*F.l1_loss(boxes[q], target[m])
                if repair_loss == "geometry-matches":
                    loss = loss + 2 * (1 - pairwise_generalized_iou(boxes[q], target[m]).diagonal()).mean()
                trusted = row["grade"] in {"Gold", "Silver"}
                if repair_loss != "trusted-matches" or trusted:
                    loss = loss + F.cross_entropy(logits[0, q], classes[m])
                    if args.matched_negatives and len(labels)>1:
                        loss = loss + (.6 if trusted else .2) * matched_hard_negatives(logits[0,q],classes[m])
            loss = loss * float(row.get("weight", 1.0))
            if not torch.isfinite(loss):
                raise ValueError("Nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total += loss.item()
            if step % 250 == 0:
                print(json.dumps({"epoch":epoch+1,"step":step,"steps":len(order),
                                  "mean_loss":total/step}),flush=True)
        temporary = checkpoint.with_suffix(".tmp")
        torch.save({"epoch": epoch+1, "model": model.state_dict(), "optimizer": optimizer.state_dict()}, temporary)
        temporary.replace(checkpoint)
        print(json.dumps({"epoch": epoch+1, "loss": total/len(order)}), flush=True)
    model.eval()
    report = []
    with torch.inference_mode():
        for row in splits["dev"]:
            if any(a["ingredient_id"] not in labels for a in row["boxes"]):
                raise ValueError("Development truth is outside training vocabulary")
            logits, boxes, target, classes = example(model, processor, args.manifest.parent, row, labels, args.device)
            values, flat = logits[0].sigmoid().flatten().topk(10)
            report.append({"id": row["id"], "target_classes": classes.tolist(), "target_boxes_cxcywh": target.tolist(),
                           "labels": (flat % len(labels)).tolist(), "boxes_cxcywh": boxes[flat // len(labels)].tolist(),
                           "scores": values.tolist()})
    model.save_pretrained(args.output / "model")
    processor.save_pretrained(args.output / "model")
    (args.output / "dev.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("weights", "manifest", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--gold-only", action="store_true")
    parser.add_argument("--balanced", action="store_true")
    parser.add_argument("--matched-negatives", action="store_true")
    parser.add_argument("--repair-loss", choices=("all-matches", "trusted-matches", "geometry-matches", "legacy"))
    train(parser.parse_args())

"""Generate indexed local contact sheets with COCO pixel-space boxes for semantic review."""
import argparse
import csv
import json
from pathlib import Path

from PIL import Image, ImageDraw

COLORS = ("#ff3366", "#33ff44", "#ff9922", "#bb66ff", "#ffee33", "#22eeff", "#3388ff", "#ff4444")
CLASSES = ("bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato")
TILE = (200, 168)
COLUMNS = 5
PAGE_SIZE = 25


def make_sheets(manifest, output):
    output.mkdir(parents=True, exist_ok=True)
    records = sorted(json.loads(manifest.read_text()), key=lambda a: (
        3 not in a["class_ids"], min(a["class_ids"], default=8), a["asset_id"]))
    with (output / "index.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["index", "asset_id", "content_sha256", "classes"])
        for idx, record in enumerate(records):
            if idx % PAGE_SIZE == 0:
                sheet = Image.new("RGB", (TILE[0]*COLUMNS, TILE[1]*(PAGE_SIZE//COLUMNS)), "#101010")
                draw = ImageDraw.Draw(sheet)
            x, y = idx % COLUMNS*TILE[0], idx % PAGE_SIZE//COLUMNS*TILE[1]
            with Image.open(record["candidate_path"]) as original:
                raw_width, raw_height = original.size
                original.thumbnail((TILE[0]-4, TILE[1]-31))
                img = original.convert("RGB")
            left = x + (TILE[0] - img.width)//2
            sheet.paste(img, (left,y))
            sx, sy = img.width/raw_width, img.height/raw_height
            for box in record["annotations"]:
                bx, by, w, h = box["bbox"]
                draw.rectangle((left+bx*sx, y+by*sy, left+(bx+w)*sx, y+(by+h)*sy),
                               outline=COLORS[box["category_id"]])
            names = ",".join(CLASSES[c] for c in record["class_ids"])
            draw.text((x+3, y+TILE[1]-30), f'{idx:03} {record["asset_id"]}', fill="white")
            draw.text((x+3, y+TILE[1]-16), names, fill="white")
            writer.writerow([idx, record["asset_id"], record["provenance"]["content_sha256"], names])
            if idx % PAGE_SIZE == PAGE_SIZE-1 or idx == len(records)-1:
                sheet.save(output / f"sheet-{idx//PAGE_SIZE:02}.jpg", quality=91)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path("data/vision/fixed_detector_v2")
    parser.add_argument("--manifest", type=Path, default=root / "candidate_manifest.json")
    parser.add_argument("--output", type=Path, default=root / "review-output")
    args = parser.parse_args()
    make_sheets(args.manifest, args.output)

"""Write the same reviewed detection boxes as RF-DETR COCO and Lite0 Pascal VOC."""
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def export(corpus, output):
    rows = [r for r in map(json.loads, (corpus / "manifest.jsonl").open()) if r["label_type"] == "reviewed_boxes"]
    keys = sorted({b["ingredient_id"] for r in rows for b in r["boxes"]})
    categories = [{"id": i, "name": key, "supercategory": "ingredient"} for i, key in enumerate(keys, 1)]
    ids = {c["name"]: c["id"] for c in categories}
    for incoming, name in (("train", "train"), ("dev", "valid"), ("test", "test")):
        subset = sorted((r for r in rows if r["split"] == incoming), key=lambda r:r["asset_id"])
        if not subset:
            continue
        coco_dir = output / "coco" / name
        voc_images = output / "voc" / name / "images"
        voc_xml = output / "voc" / name / "xml"
        for directory in (coco_dir, voc_images, voc_xml):
            directory.mkdir(parents=True, exist_ok=True)
        images, annotations = [], []
        for image_id, row in enumerate(subset, 1):
            file = Path(row["path"])
            width, height = row["width"], row["height"]
            shutil.copyfile(corpus / file, coco_dir / file.name)
            shutil.copyfile(corpus / file, voc_images / file.name)
            images.append({"id": image_id, "file_name": file.name, "width": width, "height": height,
                           "split": incoming, "domain": row["domain"]})
            xml = ET.Element("annotation")
            ET.SubElement(xml, "filename").text = file.name
            size = ET.SubElement(xml, "size")
            for tag, value in (("width", width), ("height", height), ("depth", 3)):
                ET.SubElement(size, tag).text = str(value)
            for box in row["boxes"]:
                x, y, w, h = box["bbox_xywh"]
                if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
                    raise ValueError(f'Invalid reviewed bbox: {row["asset_id"]}')
                key = box["ingredient_id"]
                annotations.append({"id":len(annotations)+1, "image_id":image_id, "category_id":ids[key],
                                    "bbox":[x, y, w, h], "area":w*h, "iscrowd":0})
                obj = ET.SubElement(xml, "object")
                ET.SubElement(obj, "name").text = key
                bbox = ET.SubElement(obj, "bndbox")
                for tag, value in (("xmin", x), ("ymin", y), ("xmax", x+w), ("ymax", y+h)):
                    ET.SubElement(bbox, tag).text = str(round(value))
            ET.ElementTree(xml).write(voc_xml / f"{file.stem}.xml", encoding="utf-8")
        (coco_dir / "_annotations.coco.json").write_text(json.dumps({"info":{}, "images":images,
                                                                 "annotations":annotations, "categories":categories})+"\n")
    (output / "classes.json").write_text(json.dumps(keys, ensure_ascii=False, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.corpus, args.output)

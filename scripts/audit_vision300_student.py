"""Check class-ID roundtrip and supervision counts against a completed student."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def audit(folder, manifest):
    experiment=json.loads((folder/"experiment.json").read_text())
    model=json.loads((folder/"model/config.json").read_text())
    actual={label:int(index) for index,label in model["id2label"].items()}
    assert actual==experiment["classes"], "Model and training class IDs differ"
    assert list(sorted(actual.values()))==list(range(len(actual))), "Class IDs are not contiguous"
    if model.get("label2id"):
        assert model["label2id"]==actual, "Reverse config mapping differs"
    payload=manifest.read_bytes()
    assert hashlib.sha256(payload).hexdigest()==experiment["manifest_sha256"]
    train=[r for r in json.loads(payload) if r["split"]=="train"]
    positive=Counter(b["ingredient_id"] for r in train for b in r["boxes"])
    assert sorted(positive)==sorted(actual,key=actual.get)
    conflicts=[r["id"] for r in train if set(r.get("verified_absent",()))&
               {b["ingredient_id"] for b in r["boxes"]}]
    assert not conflicts, f"Contradictory absence supervision: {conflicts[:5]}"
    diag=json.loads((folder/"pi-diagnostic.json").read_text())
    assert all(r["logits_shape"][-1]==len(actual) for r in diag["per_image"])
    assert all(hit["name"] in actual for r in diag["per_image"] for hit in r["detections"])
    return {"classes":len(actual),"positive_instances":sum(positive.values()),"train_images":len(train),
            "classes_under_5_instances":sum(n<5 for n in positive.values()),
            "images_with_explicit_absence":sum(bool(r.get("verified_absent")) for r in train),
            "negative_only_images":sum(not r["boxes"] for r in train),
            "images_exhaustive_for_vocabulary":sum(r.get("exhaustive_for_experiment_vocabulary",False) for r in train),
            "raw_distinct_query_boxes":sum(len({tuple(d["box"]) for d in r["detections"]}) for r in diag["per_image"]),
            "raw_emitted_query_class_pairs":sum(len(r["detections"]) for r in diag["per_image"])}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("manifest",type=Path)
    a=p.parse_args()
    print(json.dumps(audit(a.folder,a.manifest),indent=2))

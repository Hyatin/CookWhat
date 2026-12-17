"""Freeze an auditable Silver proposal population and group-random human sample."""
import argparse
import base64
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from statistics import NormalDist

from scripts.build_vision_review_batch import REVIEW
from scripts.tier_hybrid_review import records
from scripts.triage_full_hybrid_evidence import iou

POLICY = {"id":"tomato-single-openimages-v1","class":"tomato","sam_min":.85,"iou_min":.50,
          "sample_groups":26,"minimum_lower_bound":.90,"confidence_one_sided":.95}


def rows(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def jsonl(path, items):
    path.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in items))


def seeded_key(key, digest):
    return hashlib.sha256((POLICY["id"]+":"+digest+":"+key).encode()).digest()


def build(training, evidence, output, excluded):
    coco=json.loads((training/"train_review/_annotations.coco.json").read_text())
    names={r["id"]:r["name"] for r in coco["categories"]}
    images={r["source_id"]:r for r in coco["images"]}
    boxes=defaultdict(list)
    for box in coco["annotations"]:
        boxes[box["image_id"]].append(box)
    split={r["image_id"]:r for r in rows(training/"provisional-split.jsonl")}
    prior={r["image_id"] for r in rows(training/"quality-decisions.jsonl") if r["status"]!="unreviewed"}
    excluded_ids={r["id"] for r in rows(excluded)}
    prior.update(excluded_ids)
    excluded_groups={split[key]["group"] for key in excluded_ids}
    assets={r["image_id"]:r for r in rows(training.parent/"openimages/assets.jsonl")}
    frozen=hashlib.sha256(evidence.read_bytes()).hexdigest()
    groups=defaultdict(list)
    for teacher in records(evidence):
        key=teacher["image_id"]
        img=images[key]
        source=assets[key]
        if key in prior or split[key]["group"] in excluded_groups or split[key]["provisional_split"]!="train":
            continue
        if source["license"]!="https://creativecommons.org/licenses/by/2.0/" or not source.get("author"):
            continue
        upstream=boxes[img["id"]]
        if len(upstream)!=1 or names[upstream[0]["category_id"]]!=POLICY["class"]:
            continue
        box=upstream[0]
        signal=teacher["upstream_box_evidence"]
        if len(signal)!=1 or signal[0]["upstream_box_id"]!=box["id"]:
            raise ValueError(f"{key}: mismatched full evidence")
        if signal[0]["sam_score"]<POLICY["sam_min"] or not any(
            x["id"]=="tomato" and x["tier"]=="high" for x in signal[0]["siglip_candidates"]):
            continue
        if not any(x["phrase"]=="tomato" and iou(box["bbox"],x["bbox_xyxy"])>=POLICY["iou_min"]
                   for x in teacher["dino_candidates"]):
            continue
        groups[split[key]["group"]].append({"id":key,"group":split[key]["group"],"sha256":img["sha256"],
           "path":img["file_name"],"width":img["width"],"height":img["height"],
           "boxes":[{"id":box["id"],"bbox":box["bbox"],"ingredient_id":"tomato"}],
           "stratum":"番茄 · Silver 独立校准", "evidence":{"source":source["landing_url"],
              "creator":source["author"],"license":source["license"]}})
    population=[min(group,key=lambda r:seeded_key(r["id"],frozen)) for group in groups.values()]
    population.sort(key=lambda r:seeded_key(r["group"],frozen))
    if len(population)<POLICY["sample_groups"]:
        raise ValueError("Insufficient independent source groups")
    sample=population[:POLICY["sample_groups"]]
    output.mkdir(parents=True,exist_ok=True)
    jsonl(output/"population.jsonl",population)
    jsonl(output/"sample.jsonl",sample)
    page=[]
    for row in sample:
        data=(training/"train_review"/row["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=row["sha256"]:
            raise ValueError(f'Image hash mismatch: {row["id"]}')
        page.append({**row,"path":"data:image/jpeg;base64,"+base64.b64encode(data).decode()})
    guide=("仅当红框确实完整覆盖单个可用生番茄、图中没有任何漏标番茄或其他明显食材、"
           "且没有成菜、包装图案或状态歧义时选择确认。发现漏标、框不完整、身份或生熟不确定时选择相应结果。"
           "整批完成后导出 JSONL。")
    html=REVIEW.replace("逐图确认食材身份、状态、遗漏目标和框位置。需要修订时填写具体框 ID 或遗漏对象，再导出决策。",guide)
    html=html.replace("cookwhat-human-review.jsonl","cookwhat-silver-calibration-v1.jsonl")
    (output/"silver-calibration.html").write_text(html.replace("ROWS",json.dumps(page,ensure_ascii=False).replace("<","\\u003c")))
    (output/"policy.json").write_text(json.dumps({**POLICY,"evidence_sha256":frozen,"population_groups":len(population)},indent=2)+"\n")


def apply(output, review):
    policy=json.loads((output/"policy.json").read_text())
    sample={item["id"]:item for item in rows(output/"sample.jsonl")}
    decisions={}
    for item in rows(review):
        key=item["image_id"]
        if key in decisions or key not in sample or item["sha256"]!=sample[key]["sha256"]:
            raise ValueError(f"{key}: duplicate, unexpected, or corrupted review")
        if not str(item.get("reviewer","")).strip() or item["decision"] not in {"confirm","correct","reject","uncertain"}:
            raise ValueError(f"{key}: missing reviewer or invalid decision")
        decisions[key]=item
    total=len(sample)
    if decisions.keys()!=sample.keys():
        raise ValueError(f"Only {len(decisions)}/{total} independent calibration decisions were returned")
    if any(item.get("box_edits") for item in decisions.values() if item["decision"]=="confirm"):
        raise ValueError("Confirmations with box edits require explicit adjudication")
    positives = sum(item["decision"]=="confirm" for item in decisions.values())
    complete = sum(item["decision"]=="confirm" and not item.get("note","").strip()
                   for item in decisions.values())
    z=NormalDist().inv_cdf(policy["confidence_one_sided"])

    def lower_bound(count):
        rate=count/total
        return (rate+z*z/(2*total)-z*(rate*(1-rate)/total+z*z/(4*total*total))**.5)/(1+z*z/total)

    positive_lower = lower_bound(positives)
    complete_lower = lower_bound(complete)
    passed = positive_lower >= policy["minimum_lower_bound"]
    groups={item["group"] for item in sample.values()}
    eligible=[{**item,"grade":"Silver","purpose":"auxiliary_train_only","policy":policy["id"],
               "supervision":"verified_rule_positive_crop_only","exhaustive":False,
               "unlabelled_objects":"ignore"}
              for item in rows(output/"population.jsonl") if passed and item["group"] not in groups]
    jsonl(output/"silver.jsonl",eligible)
    jsonl(output/"human-positive-audit.jsonl",[
        {**sample[key],"grade":"Gold","split":"audit","state":"raw","exhaustive":not item.get("note","").strip(),
         "human_note":item.get("note",""),"reviewer":item["reviewer"]}
        for key,item in decisions.items() if item["decision"]=="confirm"])
    print(json.dumps({"approved_partial_silver":len(eligible),"audited":total,
                      "positive_identity_and_box_confirmations":positives,
                      "complete_scene_confirmations":complete,
                      "positive_lower_bound":positive_lower,"complete_lower_bound":complete_lower,
                      "complete_scene_gate_pass":complete_lower>=policy["minimum_lower_bound"]}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    prep=sub.add_parser("build")
    for name in ("training","evidence","output","excluded"):
        prep.add_argument(name,type=Path)
    verify=sub.add_parser("apply")
    for name in ("output","review"):
        verify.add_argument(name,type=Path)
    args=parser.parse_args()
    if args.action=="build":
        build(args.training,args.evidence,args.output,args.excluded)
    else:
        apply(args.output,args.review)

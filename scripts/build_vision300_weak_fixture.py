"""Generate a provenance-preserving training cohort from persisted teacher evidence."""
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path

from scripts.build_vision300_beta_fixture import perceptual, safe_box
from scripts.report_vision100_coverage import rows

POLICY = "cookwhat-weak-partial-v1"


def build(root, targets, diagnostic, output):
    scope={v["ingredient_id"]:v for v in json.loads(targets.read_text())["targets"]}
    base=root/"beta-fixture-v1"
    if (base/"manifest-with-verified-absence.json").exists():
        manifest=base/"manifest-with-verified-absence.json"
    else:
        manifest=base/"manifest.json"
    existing=json.loads(manifest.read_text())
    out=[(base/r["path"],r) for r in existing]
    archived = root.parent / "vision-300-agile/refreshed-source/manifest.json"
    if archived.exists():
        reconciled = {row["sha256"]: (src, row) for src, row in out}
        for row in json.loads(archived.read_text()):
            previous = reconciled.get(row["sha256"])
            if previous is None or (row["split"] != "train" and previous[1]["split"] == "train"):
                reconciled[row["sha256"]] = (archived.parent / row["path"], row)
        out = list(reconciled.values())
    held=[(src,row) for src,row in out if row["split"]!="train"]
    hashes=[perceptual(src)[0] for src,_ in held]
    for row in rows(diagnostic):
        hashes.append(perceptual(diagnostic.parent/row["path"])[0])
    groups={row["group"] for _,row in held}
    seen={row["sha256"] for _,row in out}
    seen.update(row["sha256"] for row in rows(diagnostic))
    ids={row["id"] for _,row in out}
    pools=defaultdict(list)
    for wave in sorted(root.glob("teacher-wave-*")):
        for record in rows(wave/"evidence.final.jsonl"):
            label=record.get("source_hint")
            if label not in scope or not record.get("dino") or not record.get("internvl"):
                continue
            if (record["sha256"] in seen or record.get("original_sha256") in seen
                    or record["id"] in ids or record["source_group_id"] in groups):
                continue
            if not record["source_license"].startswith(("https://creativecommons.org/licenses/by/",
                          "https://creativecommons.org/licenses/by-sa/", "https://creativecommons.org/publicdomain/zero/")):
                continue
            if scope[label]["evidence_requirement"]=="ocr_or_gtin_corroboration_required":
                continue
            # A prompted localizer alone may hallucinate. A source hint supplies a
            # weak prior; stronger cross-model agreement gets a higher weight.
            strong=record["semantic_supports_hint"]
            localized=record["dino"]
            w,h=localized["image_size"]
            selected=[]
            for i,box in enumerate(sorted(localized["predictions"],key=lambda x:-x["score"])):
                term=box["name"].strip().lower()
                prompts={x.strip().lower() for x in record.get("localization_prompts",[scope[label]["labels"]["en"]])}
                if term not in prompts or box["score"] < (.42 if strong else .57):
                    continue
                x,y,u,v=box["bbox_xyxy"]
                x,y,u,v=max(0,x),max(0,y),min(w,u),min(h,v)
                if (u-x)*(v-y)<.006*w*h or (u-x)*(v-y)>.96*w*h:
                    continue
                selected.append({"id":f"{record['id']}:{i}","ingredient_id":label,
                                 "bbox":[x,y,u-x,v-y],"teacher_score":box["score"]})
                if len(selected)==6:
                    break
            if selected:
                pools[label].append((strong,wave,record,selected))

    legacy=root.parent/"hybrid-scale"
    old_assets={r["image_id"]:r for r in rows(legacy/"openimages/assets.jsonl")
                if r.get("status")=="staged_upstream_boxes"}
    old_root=legacy/"training/train_review"
    for row in rows(root/"existing-teacher-lanes.jsonl"):
        if row["split"]!="train" or row["calibration_only"] or row["image_id"] in ids:
            continue
        asset=old_assets.get(row["image_id"])
        if not asset or not asset.get("author") or asset["sha256"]!=row["sha256"]:
            continue
        approved=[{"id":b["upstream_box_id"],"ingredient_id":b["ingredient_id"],"bbox":b["bbox"]}
                  for b in row["proposals"] if b["ingredient_id"] in scope and (b["dino_max_iou"] or 0)>=.65
                  and b["siglip_high_agrees"]]
        for label in sorted({b["ingredient_id"] for b in approved}):
            record={"id":row["image_id"],"path":row["image_id"]+".jpg","sha256":row["sha256"],
                    "source_license":asset["license"],"source_url":asset["landing_url"],
                    "source_group_id":asset["author_profile"] or asset["author"],"historical_fp32":True}
            pools[label].append((True,old_root,record,approved))
    additions=Counter()
    for label,items in sorted(pools.items(),key=lambda x:len(x[1])):
        for strong,wave,record,proposal in sorted(items,key=lambda x:(not x[0],x[2]["sha256"])):
            if additions[label]>=180:
                break
            if record["sha256"] in seen or record["id"] in ids or record["source_group_id"] in groups:
                continue
            src=wave/record["path"]
            if not src.is_file() or hashlib.sha256(src.read_bytes()).hexdigest()!=record["sha256"]:
                continue
            try:
                phash,(width,height)=perceptual(src)
            except (OSError,ValueError,TypeError):
                continue
            if any((phash^h).bit_count()<=6 for h in hashes):
                continue
            if record.get("historical_fp32"):
                boxes=proposal
            else:
                tw,th=record["dino"]["image_size"]
                boxes=[{**b,"bbox":[v*(width/tw if i%2==0 else height/th)
                                     for i,v in enumerate(b["bbox"])]} for b in proposal]
            boxes=[b for b in boxes if safe_box(b,width,height,scope)]
            if not boxes:
                continue
            ids.add(record["id"])
            seen.add(record["sha256"])
            additions[label]+=1
            out.append((src,{"id":record["id"],"sha256":record["sha256"],"size":[width,height],
                             "grade":"Bronze","weight":.42 if strong else .20,"split":"train","boxes":boxes,
                             "group":record["source_group_id"],"source_url":record["source_url"],
                             "license":record["source_license"],"evidence":str(wave)}))

    train=[r for _,r in out if r["split"]=="train"]
    summary={"training_images":len(train),"training_boxes":sum(len(r["boxes"]) for r in train),
             "training_classes":len({b["ingredient_id"] for r in train for b in r["boxes"]}),
             "by_grade":dict(Counter(r["grade"] for r in train)),"weak_images_by_primary":dict(additions)}
    output.mkdir(parents=True,exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    prepared=[]
    for src,row in out:
        path="images/"+row["sha256"]+src.suffix.lower()
        dest=output/path
        if not dest.exists():
            os.link(src,dest)
        prepared.append({**row,"path":path})
    payload=json.dumps(prepared,ensure_ascii=False,indent=2).encode()
    temporary=output/"manifest.tmp"
    temporary.write_bytes(payload)
    temporary.replace(output/"manifest.json")
    audit=json.dumps(summary,ensure_ascii=False,indent=2).encode()
    (output/"weak-audit.json").write_bytes(audit)
    receipt={"policy":POLICY,"audit_sha256":hashlib.sha256(audit).hexdigest(),
             "manifest_sha256":hashlib.sha256(payload).hexdigest()}
    temporary=output/"quality-receipt.tmp"
    temporary.write_text(json.dumps(receipt))
    temporary.replace(output/"quality-receipt.json")
    return summary

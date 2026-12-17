"""Publish an offline human review packet and validate its returned Gold labels."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from scripts.build_vision_review_batch import REVIEW
from scripts.build_vision_silver_pilot import jsonl, rows

STATES = {"raw","cooked","processed","packaged"}


def build(batch, split_file, output, fusion):
    source = (batch/"index.html").read_text()
    embedded = re.search(r'<script type="application/json" id="data">(.*?)</script>',source,re.S)
    groups = {r["image_id"]:r for r in rows(split_file)}
    semantic = {r["image_id"]:r for r in rows(fusion)} if fusion else {}
    output.mkdir(parents=True,exist_ok=True)
    records, page = [], []
    for row in json.loads(embedded[1]):
        group = groups[row["id"]]
        payload = (batch/row["path"]).read_bytes()
        if hashlib.sha256(payload).hexdigest()!=group["sha256"] or row["sha256"]!=group["sha256"]:
            raise ValueError(f'Bad source digest: {row["id"]}')
        evidence = row["evidence"]
        if row["id"] in semantic:
            result = semantic[row["id"]]
            if result["sha256"]!=row["sha256"]:
                raise ValueError("Semantic evidence digest mismatch")
            evidence={**evidence,"additional_semantic_teacher":result}
        records.append({**row,"group":group["group"],"split":group["provisional_split"],
                        "source_asset":evidence["upstream"],"license":evidence["license"]})
        page.append({**row,"evidence":evidence,"path":"data:image/jpeg;base64,"+base64.b64encode(payload).decode()})
    html=REVIEW.replace("cookwhat-human-review.jsonl","cookwhat-gold-v1.jsonl")
    html=html.replace("逐图确认食材身份、状态、遗漏目标和框位置。需要修订时填写具体框 ID 或遗漏对象，再导出决策。",
        "先检查原图，然后选择结果。只有确认整张图的所有目标都已框出，并能确认共同食材状态时，才勾选完整并导出。"
        "有多种无法统一记录的状态或无法判定的食材时，选择不确定。纠正或新增框可以填在补框栏。")
    html=html.replace('  function save(){saved[row.id]={decision:select.value,note:note.value,edits:edits.value};',
        '''  const state=document.createElement("select");state.setAttribute("aria-label","食材状态");
  for(const [code,label] of [["","选择共同状态"],["raw","生鲜"],["cooked","熟制"],["processed","加工"],["packaged","包装"]]){
    const option=document.createElement("option");option.value=code;option.textContent=label;state.append(option);
  }
  const completeness=document.createElement("label");
  const checked=document.createElement("input");checked.type="checkbox";
  completeness.append(checked,document.createTextNode("已核查所有可见目标及漏框"));
  state.value=saved[row.id]?.state||"";checked.checked=saved[row.id]?.exhaustive||false;
  state.onchange=save;checked.onchange=save;node.append(state,completeness);
  function save(){saved[row.id]={decision:select.value,note:note.value,edits:edits.value,state:state.value,exhaustive:checked.checked};''')
    html=html.replace("const {decision,note,edits}=saved[row.id];","const {decision,note,edits,state,exhaustive}=saved[row.id];")
    html=html.replace("    out.push({image_id:row.id,sha256:row.sha256,reviewer,decision,note,box_edits:boxes});",
        '''    if((decision==="confirm"||decision==="correct")&&(!state||!exhaustive)){
      status.textContent="请补充 "+row.id+" 的状态和完整性";return;
    }
    out.push({image_id:row.id,sha256:row.sha256,reviewer,decision,note,box_edits:boxes,state,exhaustive});''')
    html=html.replace('const key="cookwhat-review-"','const key="cookwhat-gold-v1-"')
    (output/"gold-review.html").write_text(html.replace("ROWS",json.dumps(page,ensure_ascii=False).replace("<","\\u003c")))
    jsonl(output/"packet.jsonl",records)
    print(json.dumps({"images":len(records),"splits":Counter(r["split"] for r in records),
                      "semantic_evidence_attached":len(semantic)},ensure_ascii=False))


def apply(packet, review, inventory, output):
    images={r["id"]:r for r in rows(packet)}
    canonical={r["ingredient_id"] for r in rows(inventory)}
    seen=set()
    gold=[]
    for decision in rows(review):
        key=decision["image_id"]
        img=images[key]
        if key in seen or img["sha256"]!=decision["sha256"] or not str(decision.get("reviewer","")).strip():
            raise ValueError(f"{key}: duplicate, missing reviewer or mismatching digest")
        seen.add(key)
        if decision["decision"] not in {"confirm","correct","reject","uncertain"}:
            raise ValueError(f"{key}: invalid decision")
        if decision["decision"] in {"reject","uncertain"}:
            continue
        if decision.get("exhaustive") is not True or decision.get("state") not in STATES:
            raise ValueError(f"{key}: missing state or completion check")
        boxes={r["id"]:r.copy() for r in img["boxes"]}
        edited=set()
        for index,edit in enumerate(decision.get("box_edits",[])):
            original=edit["box_id"]
            if original is not None and (original not in boxes or original in edited):
                raise ValueError(f"{key}: unknown or repeated box ID")
            if original is not None:
                edited.add(original)
            item_id=original if original is not None else f"human:{key}:{index}"
            boxes[item_id]={"id":item_id,"bbox":edit["bbox"],"ingredient_id":edit["ingredient_id"]}
        if decision["decision"]=="correct" and not decision.get("box_edits"):
            raise ValueError(f"{key}: correction needs a box edit")
        for box in boxes.values():
            x,y,w,h=box["bbox"]
            if box["ingredient_id"] not in canonical or not (0<=x<x+w<=img["width"] and 0<=y<y+h<=img["height"]):
                raise ValueError(f"{key}: invalid ingredient or pixel-space box")
        gold.append({"image_id":key,"sha256":img["sha256"],"source_asset":img["source_asset"],
                     "license":img["license"],"group":img["group"],"split":img["split"],"grade":"Gold",
                     "reviewer":decision["reviewer"],"state":decision["state"],"boxes":list(boxes.values()),
                     "label_origin":"human_verified","dataset_gate_required":True})
    jsonl(output,gold)
    print(json.dumps({"reviewed":len(seen),"gold":len(gold),"splits":Counter(r["split"] for r in gold)}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    prep=sub.add_parser("build")
    for name in ("batch","split","output"):
        prep.add_argument(name,type=Path)
    prep.add_argument("--fusion",type=Path)
    verify=sub.add_parser("apply")
    for name in ("packet","review","inventory","output"):
        verify.add_argument(name,type=Path)
    args=parser.parse_args()
    if args.action=="build":
        build(args.batch,args.split,args.output,args.fusion)
    else:
        apply(args.packet,args.review,args.inventory,args.output)

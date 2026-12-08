"""Generate a private, resumable human-review batch from preserved teacher evidence."""
import argparse
from collections import Counter, defaultdict
import hashlib
import html
import json
from pathlib import Path
import shutil

from scripts.tier_hybrid_review import records

REVIEW = """<!doctype html><meta charset="utf-8"><title>CookWhat · 视觉标注审核</title>
<style>body{font:16px system-ui;max-width:1080px;margin:2rem auto;padding:0 1rem}
article{border-top:1px solid #999;padding:1rem 0}img{max-width:100%;display:block}
figure{margin:.5rem 0;position:relative;width:min(760px,100%)}.box{position:absolute;border:2px solid #ff3344;
font:bold 12px system-ui;color:#fff;text-shadow:1px 1px #000;pointer-events:none}
label{display:block;margin:.5rem 0}textarea{width:98%}button{padding:.5rem}summary{cursor:pointer}</style>
<h1>CookWhat 视觉标注审核</h1>
<p>逐图确认食材身份、状态、遗漏目标和框位置。需要修订时填写具体框 ID 或遗漏对象，再导出决策。</p>
<label>审核人 <input id="reviewer" autocomplete="off"></label>
<button id="download">导出已决定的 JSONL</button><span id="status"></span>
<main id="list"></main>
<script type="application/json" id="data">ROWS</script>
<script>
const data=JSON.parse(document.querySelector("#data").textContent);
const key="cookwhat-review-"+data.map(r=>r.id).join("-");
let saved={};
try { saved=JSON.parse(localStorage.getItem(key)||"{}"); } catch {}
const list=document.querySelector("#list");
for(const row of data){
  const node=document.createElement("article");
  const heading=document.createElement("h2"); heading.textContent=row.id+" · "+row.stratum; node.append(heading);
  const figure=document.createElement("figure");
  const img=document.createElement("img");img.src=row.path;img.alt="厨房场景 "+row.id;img.loading="lazy";figure.append(img);
  for(const item of row.boxes){
    const box=document.createElement("span");box.className="box";
    const [x,y,w,h]=item.bbox;
    Object.assign(box.style,{left:(100*x/row.width)+"%",top:(100*y/row.height)+"%",
      width:(100*w/row.width)+"%",height:(100*h/row.height)+"%"});
    box.textContent=item.id+" "+item.ingredient_id;figure.append(box);
  }
  node.append(figure);
  const evidence=document.createElement("details");const title=document.createElement("summary");
  title.textContent="来源与模型证据";evidence.append(title);
  const pre=document.createElement("pre");pre.style.whiteSpace="pre-wrap";pre.textContent=JSON.stringify(row.evidence,null,2);evidence.append(pre);node.append(evidence);
  const select=document.createElement("select");select.setAttribute("aria-label","审核结果");
  for(const [v,t] of [["","未决定"],["confirm","确认可见身份、状态和框"],["correct","需修订"],["reject","剔除"],["uncertain","不确定"]]){
    const option=document.createElement("option");option.value=v;option.textContent=t;select.append(option);
  }
  const note=document.createElement("textarea");note.placeholder="修订依据、状态、框 ID 或漏标食材";
  const edits=document.createElement("textarea");
  edits.placeholder='可选框修订 JSON，如 [{"box_id":null,"ingredient_id":"onion","bbox":[20,30,120,90]}]';
  edits.setAttribute("aria-label","框修订");edits.rows=2;
  select.value=saved[row.id]?.decision||"";note.value=saved[row.id]?.note||"";edits.value=saved[row.id]?.edits||"";
  function save(){saved[row.id]={decision:select.value,note:note.value,edits:edits.value};try{localStorage.setItem(key,JSON.stringify(saved));}catch{}}
  select.onchange=save;note.oninput=save;edits.oninput=save;node.append(select,note,edits);list.append(node);
}
document.querySelector("#download").onclick=()=>{
  const reviewer=document.querySelector("#reviewer").value.trim();
  const status=document.querySelector("#status");
  if(!reviewer){status.textContent="请填写审核人";return}
  const out=[];
  for(const row of data.filter(r=>saved[r.id]?.decision)){
    const {decision,note,edits}=saved[row.id];
    if(decision!=="confirm"&&!note.trim()){status.textContent="请补充 "+row.id+" 的审核依据";return}
    let boxes=[];
    if(edits?.trim()){
      try{
        boxes=JSON.parse(edits);
        if(!Array.isArray(boxes)||boxes.some(box=>{
          const [x,y,w,h]=box.bbox||[];
          return !box.ingredient_id||box.bbox?.length!==4||![x,y,w,h].every(Number.isFinite)||
            x<0||y<0||w<=0||h<=0||x+w>row.width||y+h>row.height||
            (box.box_id!==null&&!row.boxes.some(b=>b.id===box.box_id));
        }))throw Error();
      }catch{status.textContent="请检查 "+row.id+" 的框 ID 或像素坐标";return}
    }
    out.push({image_id:row.id,sha256:row.sha256,reviewer,decision,note,box_edits:boxes});
  }
  if(!out.length){status.textContent="还没有可导出的审核决定";return}
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([out.map(o=>JSON.stringify(o)).join("\\n")+"\\n"],{type:"application/x-ndjson"}));
  a.download="cookwhat-human-review.jsonl";a.click();URL.revokeObjectURL(a.href);status.textContent="已导出 "+out.length+" 条";
};
</script>"""


def batch(training, evidence, output, decisions):
    coco = json.loads((training / "train_review/_annotations.coco.json").read_text())
    images = {r["source_id"]:r for r in coco["images"]}
    classes = {r["id"]:r["name"] for r in coco["categories"]}
    boxes = defaultdict(list)
    for r in coco["annotations"]:
        boxes[r["image_id"]].append({"id":r["id"],"bbox":r["bbox"],"ingredient_id":classes[r["category_id"]]})
    prior = {r["image_id"]:r["status"] for file in decisions for r in map(json.loads,file.open())}
    groups = {r["image_id"]:r["group"] for r in map(json.loads,(training/"provisional-split.jsonl").open())}
    ids = set()
    seen_groups = set()
    tally = Counter()
    selected = []
    triage = list(map(json.loads,(training/"full-review-triage.final.jsonl").open()))
    pool = sorted(triage,key=lambda r:hashlib.sha256(("vision-wp3-v1:"+r["sha256"]).encode()).digest())
    strata = ["possible_wrong_scene_or_state","possible_omitted_or_misclassified_box",
              "possible_crop_class_conflict","possible_box_geometry_or_segmentation_issue",
              "cabbage_subtype_mapping_required","no_model_flag"]
    for flag in strata:
        for item in pool:
            key = item["image_id"]
            issues = item["issues"]
            if key in prior or key in ids or groups[key] in seen_groups:
                continue
            if (flag == "no_model_flag" and issues) or (flag != "no_model_flag" and flag not in issues):
                continue
            selected.append((flag,item))
            ids.add(key)
            seen_groups.add(groups[key])
            tally[flag] += 1
            if tally[flag] == 3:
                break
    teacher = {r["image_id"]:r for r in records(evidence) if r["image_id"] in ids}
    sources = {r["image_id"]:r for r in map(json.loads,(training.parent/"openimages/assets.jsonl").open())
               if r["image_id"] in ids}
    output.mkdir(parents=True,exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    rows = []
    for flag,item in selected:
        key = item["image_id"]
        img = images[key]
        path = "images/"+img["file_name"]
        shutil.copyfile(training/"train_review"/img["file_name"],output/path)
        raw = teacher[key]
        source = sources[key]
        info = {"issues":item["issues"],"upstream":source["landing_url"],"license":source["license"],
                "artifact_identity":raw["artifacts"],"dino_candidates":raw["dino_candidates"],
                "sam_siglip":[{k:v for k,v in b.items() if k != "mask_rle"} for b in raw["upstream_box_evidence"]]}
        rows.append({"id":key,"sha256":item["sha256"],"path":path,"stratum":flag,"width":img["width"],
                     "height":img["height"],"boxes":boxes[img["id"]],"evidence":info})
    (output/"index.html").write_text(REVIEW.replace("ROWS",json.dumps(rows,ensure_ascii=False).replace("<","\\u003c")))
    (output/"roster.jsonl").write_text("".join(json.dumps({k:r[k] for k in ("id","sha256","path","stratum")},
                                                          ensure_ascii=False)+"\n" for r in rows))
    calibration = defaultdict(Counter)
    for record in triage:
        key = record["image_id"]
        if key in prior:
            flags = record["issues"].keys() or ["no_model_flag"]
            for flag in flags:
                calibration[flag][prior[key]] += 1
    print(json.dumps({"selected":tally,"historical_review_flag_overlap":calibration,
                      "historical_is_nonrepresentative":True,"grade":"Bronze"},
                     ensure_ascii=False,indent=2))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("training","evidence","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--decisions",nargs="+",type=Path,required=True)
    args=parser.parse_args()
    batch(args.training,args.evidence,args.output,args.decisions)

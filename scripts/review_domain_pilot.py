"""Generate a local photo review page and export reviewer decisions as split manifests."""
import argparse
import json
from pathlib import Path


PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>CookWhat 食材审核</title>
<style>
:root{color-scheme:light dark}body{font:16px sans-serif;margin:1.2rem auto;max-width:68rem;padding:0 1rem}
img{display:block;max-height:53vh;max-width:100%;margin:auto}a,button,select{margin:.25rem}
fieldset{display:flex;flex-wrap:wrap;gap:.7rem}#thumbs{display:flex;overflow:auto}#thumbs img{width:70px;height:53px;object-fit:cover}
</style>
<h1>CookWhat 食材审核</h1>
<p>检查画面里全部目标食材。模型建议和类别提示需逐图核实。</p>
<p id="progress" role="status"></p><div id="thumbs"></div><img id="photo" alt="待审核的食材照片">
<p><a id="source" target="_blank" rel="noreferrer">原始来源</a><span id="evidence"></span></p>
<fieldset id="labels"><legend>可确认的食材</legend></fieldset>
<p><label>集合 <select id="split"><option>train</option><option>calibration</option><option>test</option></select></label>
<button id="accept">确认 A</button><button id="reject">拒绝 R</button>
<button id="prev">上一张 ←</button><button id="next">下一张 →</button><button id="download">导出审核记录</button></p>
<script id="data" type="application/json">__DATA__</script>
<script>
const {photos,classes,batch} = JSON.parse(document.querySelector('#data').textContent);
const get = id => document.getElementById(id);
let decisions = {}, pos = 0;
const storageKey = 'cookwhat-review-' + batch;
try { decisions = JSON.parse(localStorage.getItem(storageKey) || '{}'); } catch {}
function render() {
  const shot = photos[pos], old = decisions[shot.sha256];
  get('progress').textContent = (pos+1) + '/' + photos.length + ' · 已审 ' + Object.keys(decisions).length;
  get('photo').src = shot.path;
  get('source').href = shot.source;
  get('evidence').textContent = shot.label_evidence + ' · ' + shot.source_labels.join(', ') +
    ' · 模型建议 ' + (shot.model_labels || []).join(', ') + ' · ' + shot.license;
  get('split').value = old?.split || (shot.suggested_split === 'review' ? 'test' : shot.suggested_split);
  const fields = get('labels');
  fields.querySelectorAll('label').forEach(label => label.remove());
  for (const key of classes) {
    const label = document.createElement('label'), box = document.createElement('input');
    box.type = 'checkbox'; box.value = key;
    box.checked = (old?.labels || shot.source_labels).includes(key);
    label.append(box,key); fields.append(label);
  }
  get('thumbs').replaceChildren();
  photos.slice(Math.max(0,pos-5),pos+6).forEach(item => {
    const button = document.createElement('button'), thumb = document.createElement('img');
    thumb.loading = 'lazy'; thumb.src = item.path; thumb.alt = item.source_labels.join(', ');
    button.append(thumb); button.onclick = () => { pos = photos.indexOf(item); render(); };
    get('thumbs').append(button);
  });
}
function move(step) { pos = Math.max(0, Math.min(photos.length-1, pos+step)); render(); }
function decide(accepted) {
  decisions[photos[pos].sha256] = {accepted, split:get('split').value,
    labels:[...get('labels').querySelectorAll('input:checked')].map(box => box.value)};
  try { localStorage.setItem(storageKey,JSON.stringify(decisions)); } catch {}
  move(1);
}
get('accept').onclick = () => decide(true);
get('reject').onclick = () => decide(false);
get('prev').onclick = () => move(-1);
get('next').onclick = () => move(1);
get('download').onclick = () => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(decisions,null,2)],{type:'application/json'}));
  a.download = 'pilot-decisions.json'; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href),1000);
};
document.addEventListener('keydown', event => {
  if (['SELECT','INPUT','BUTTON','A'].includes(event.target.tagName) || event.repeat) return;
  const action = {ArrowLeft:() => move(-1),ArrowRight:() => move(1),a:() => decide(true),r:() => decide(false)}[event.key];
  if (action) { event.preventDefault(); action(); }
});
render();
</script>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--decisions", type=Path)
    parser.add_argument("--reviewer")
    args = parser.parse_args()
    candidates = [row for row in json.loads((args.directory / "candidates.json").read_text())
                  if row.get("review") != "excluded"]
    classes = json.loads((args.directory / "classes.json").read_text())
    if not args.decisions:
        payload = json.dumps(dict(photos=candidates, classes=classes, batch=candidates[0]["sha256"]), ensure_ascii=False)
        (args.directory / "review.html").write_text(PAGE.replace("__DATA__", payload.replace("<", "\\u003c")))
        return

    if not args.reviewer:
        parser.error("--reviewer must identify the human who made the supplied decisions")
    decisions = json.loads(args.decisions.read_text())
    splits = {key: [] for key in ("train", "calibration", "test")}
    for row in candidates:
        result = decisions.get(row["sha256"])
        if not result or not result["accepted"]:
            continue
        if not set(result["labels"]) <= set(classes):
            raise ValueError(f"Unknown label for {row['asset']}")
        split = result["split"]
        suggested = row["suggested_split"]
        if suggested != "review" and split != suggested:
            raise ValueError("Grocery Store dataset split cannot be reassigned")
        splits[split].append(dict(row, labels=result["labels"], split=split, reviewer=args.reviewer,
                                  rights_verified=True, labels_complete=True))
    for split, rows in splits.items():
        (args.directory / f"{split}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        print(split, len(rows))


if __name__ == "__main__":
    main()

"""Measure language coverage and catalog identity against the previous release."""
import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sqlite3

from build_bilingual_candidate import valid


class TemplateCoverage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.checked = 0
        self.defects = []
        self.translated = []
        self.tags = []

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        for prefix in ("data-", "data-aria-"):
            zh, en = attributes.get(prefix + "zh"), attributes.get(prefix + "en")
            if zh is not None or en is not None:
                self.checked += 1
                if not valid(zh, "zh-CN") or not valid(en, "en"):
                    self.defects.append([self.getpos()[0], zh, en])
        if tag in {"meta", "link", "input"}:
            return
        self.tags.append(tag)
        self.translated.append("data-zh" in attributes)

    def handle_endtag(self, tag):
        if tag in self.tags:
            index = len(self.tags) - 1 - self.tags[::-1].index(tag)
            del self.tags[index:]
            del self.translated[index:]

    def handle_data(self, data):
        data = data.strip()
        if data and not any(self.translated) and data not in {
            "CookWhat", "简体中文", "English", "CookWhat · 今天做什么"
        }:
            self.defects.append([self.getpos()[0], data])


def compare(baseline, candidate):
    with sqlite3.connect(candidate.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.execute("ATTACH DATABASE ? AS baseline", (baseline.resolve().as_uri() + "?mode=ro",))
        tables = ("dishes", "recipe_variants", "recipe_steps", "recipe_ingredients", "recipe_equipment",
                  "ingredients", "cuisines", "equipment", "recipe_sources")
        preserved = {}
        for table in tables:
            count = db.execute(f"SELECT count(*) FROM main.{table}").fetchone()[0]
            removed = db.execute(f"SELECT * FROM baseline.{table} EXCEPT SELECT * FROM main.{table}").fetchone()
            added = db.execute(f"SELECT * FROM main.{table} EXCEPT SELECT * FROM baseline.{table}").fetchone()
            if removed or added:
                raise ValueError(f"Structured source records changed in {table}")
            preserved[table] = count
        tools = json.loads((Path(__file__).resolve().parents[1] / "data/mappings/kitchen_equipment.json").read_text())
        ids = {key for key, in db.execute("SELECT id FROM equipment")}
        mapped = tools["items"].keys() | tools["aliases"].keys() | tools["composites"].keys() | tools["conditions"].keys()
        mapped.update(key for _, _, _, keys in tools["specifications"].values() for key in keys)
        untranslated = sorted(ids - mapped)
        for key, (_, zh, en) in tools["items"].items():
            if not valid(zh, "zh-CN") or not valid(en, "en"):
                untranslated.append(key)
        return preserved, {"total": len(ids), "unmapped_or_untranslated": untranslated}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    structured, equipment = compare(args.baseline, args.candidate)
    root = Path(__file__).resolve().parents[1] / "backend/app/web"
    template = TemplateCoverage()
    template.feed((root / "index.html").read_text())
    js = {}
    literal = r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
    pair = re.compile(rf"\btr\(\s*({literal})\s*,\s*({literal})")
    for filename in ("app.js", "account.js"):
        script = (root / "static" / filename).read_text()
        pairs = pair.findall(script)
        js[filename] = {
            "literal_pairs": len(pairs),
            "calls_to_review": len(re.findall(r"\btr\(", script)) - len(pairs),
            "invalid_pairs": [p for p in pairs if p != ("'、'", "', '")
                              and (not valid(p[0], "zh-CN") or not valid(p[1], "en"))],
        }
    print(json.dumps({"structured_records_preserved": structured, "equipment": equipment,
                      "template_pairs": template.checked, "template_defects": template.defects,
                      "javascript_literals": js}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

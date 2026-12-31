"""Prompt construction for recipe translation jobs.

Rules enforced here mirror the quality checks:
- keep every number/quantity/time/temperature exactly (digits stay digits,
  no unit/temperature conversion)
- ingredient names come from the canonical ingredient library (3631 entries);
  the model never invents ingredients, steps or intros
- empty source stays empty; out-of-scope (null) fields stay null
- natural cooking language in the target culture, not translationese
"""

from __future__ import annotations

import json

SYSTEM_TEMPLATE = """You are a professional culinary translator localizing structured recipes \
from {src_lang} to {tgt_lang}. You return only one JSON object, no commentary.

Hard rules:
1. Translate every non-empty string value in the INPUT JSON. Keep the JSON structure, \
keys, list order, "number" and "index" values exactly as given.
2. Preserve every digit-based quantity, weight, volume, time and temperature exactly. \
Digits stay digits ("2" stays "2", "1/2" stays "1/2", "180" stays "180"). Never convert \
units or temperatures; you may localize the unit word itself (gram/克, teaspoon/茶匙, \
minute/分钟). Make temperature units explicit and unambiguous: US "degrees" renders as \
"°F/华氏度", Chinese "度" in oven/heat contexts renders as "°C/摄氏度" — keep the number \
unchanged.
3. Number words may be translated as number words ("分三次" <-> "in three batches") — \
do not turn them into digits and do not change their value.
4. For ingredient names use the provided "name_target_library" values verbatim whenever \
the text names that ingredient. Never invent ingredients, quantities, steps, tips or \
descriptions that are not in the input.
5. null fields are out of scope: output null for them. Empty-string fields stay empty \
strings. Do not merge, split or reorder steps or ingredient lines.
6. Natural {tgt_lang} cooking language ({style}), not literal translationese. Keep \
technique terms idiomatic (e.g. blanch, deglaze, 焯水, 热锅凉油). Keep proper nouns and \
brand names in their usual form.
7. Output MUST be a single JSON object with exactly these keys: \
"name_variant", "name_dish", "description", "ingredients", "steps". \
"ingredients" items: {{"index", "quantity_text", "notes"}}. \
"steps" items: {{"number", "instruction", "tips"}}."""

STYLE = {
    "en": "recipe English: imperative voice, concise (\"Sear until browned\")",
    "zh-CN": "中餐菜谱表达习惯：简洁祈使句（如“热锅凉油，下肉丝滑散”），避免翻译腔",
}

LANG_NAME = {"en": "English", "zh-CN": "Chinese (Simplified)"}


def build_messages(work_payload: dict, source_locale: str, target_locale: str) -> list[dict]:
    src_lang = LANG_NAME.get(source_locale, source_locale)
    tgt_lang = LANG_NAME.get(target_locale, target_locale)
    style = STYLE.get(target_locale, "")
    system = SYSTEM_TEMPLATE.format(src_lang=src_lang, tgt_lang=tgt_lang, style=style)

    glossary = []
    seen = set()
    for it in work_payload.get("ingredients") or []:
        pair = (it.get("name_source"), it.get("name_target_library"))
        if pair[0] and pair[1] and pair not in seen:
            seen.add(pair)
            glossary.append({"name_source": pair[0], "name_target_library": pair[1]})

    user_obj = {
        "task": f"Translate this recipe from {src_lang} to {tgt_lang}.",
        "ingredient_name_glossary": glossary,
        "input": work_payload,
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user_obj, ensure_ascii=False)},
    ]


def max_tokens_for(work_payload: dict) -> int:
    """Output budget. mimo-v2.6-pro reasoning tokens count against
    completion_tokens, so keep generous headroom (see trial-100 truncations)."""
    n = len(work_payload.get("steps") or []) + len(work_payload.get("ingredients") or [])
    desc = len(work_payload.get("description") or "") // 2
    return max(3000, min(12000, 2500 + 150 * n + desc))


def normalize_output(raw: dict, work_payload: dict, source_locale: str,
                     target_locale: str) -> dict:
    """Force the output shape back onto the payload skeleton.

    Out-of-scope (None) fields are forced back to null even if the model
    filled them (the quality check will flag the fabrication).
    """
    out = {
        "name_variant": raw.get("name_variant"),
        "name_dish": raw.get("name_dish"),
        "description": raw.get("description"),
        "ingredients": [],
        "steps": [],
    }
    for s in work_payload.get("ingredients") or []:
        o = next((x for x in (raw.get("ingredients") or [])
                  if x.get("index") == s["index"]), {})
        out["ingredients"].append({
            "index": s["index"],
            "quantity_text": o.get("quantity_text"),
            "notes": o.get("notes"),
        })
    for s in work_payload.get("steps") or []:
        o = next((x for x in (raw.get("steps") or [])
                  if x.get("number") == s["number"]), {})
        out["steps"].append({
            "number": s["number"],
            "instruction": o.get("instruction"),
            "tips": o.get("tips"),
        })
    for key in ("name_variant", "name_dish", "description"):
        if work_payload.get(key) is None and not (out.get(key) or "").strip():
            out[key] = None
    return out

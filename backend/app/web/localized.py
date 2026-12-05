"""Presentation fallbacks that never expose registry keys in API display fields."""
import re

HAN = re.compile(r"[\u3400-\u9fff]")
INTERNAL = re.compile(r"\b(?:[a-z][a-z0-9]*_)+[a-z0-9]+\b|\]\(|<unk>", re.I)
VARIANT_LABELS = {
    "howtocook": ("原始菜谱版本", "Source recipe version"),
    "home_style": ("家常版", "Home-style version"),
    "traditional": ("传统版", "Traditional version"),
    "simplified": ("简化版", "Simplified version"),
}


def label(value, locale, missing=None):
    if (value and not INTERNAL.search(value) and
            (locale != "en" or not HAN.search(value))):
        return value
    return missing if missing is not None else (
        "Translation unavailable" if locale == "en" else "名称待补充"
    )


def recipe_text(records, field, locale):
    original = next((getattr(row, field) for row in records
                     if row.locale == "zh-CN" and getattr(row, field)), None)
    if locale == "zh-CN":
        if not original:
            return None
        return re.sub(r"!?\[([^\]]*)\]\((?:https?://|\.{0,2}/)[^\s)]+\)", r"\1", original).replace("**", "").replace("`", "")
    english = next((getattr(row, field) for row in records
                    if row.locale == locale and getattr(row, field)), None)
    return label(english, locale) if english or original else None

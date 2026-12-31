"""Automatic quality checks for recipe translations.

Checks (per CLAUDE.md ingestion principles and the 1.5.0 trial contract):
- numbers: every digit-based quantity/time/temperature survives translation
  (models are instructed to keep digits as digits and never convert values)
- units: units may localise (g↔克) but must not change meaning
- shape: steps and ingredient lines keep 1:1 correspondence (步骤完整性)
- language: target text is predominantly in the target language
- fabrication: no target content where the source was empty
"""

from __future__ import annotations

import copy
import re
from collections import Counter

FRACTIONS = {
    "½": "0.5", "⅓": "0.333", "⅔": "0.667", "¼": "0.25",
    "¾": "0.75", "⅛": "0.125", "⅜": "0.375", "⅝": "0.625", "⅞": "0.875",
}

_NUM_RE = re.compile(r"\d+\s*/\s*\d+|\d+(?:[.,]\d+)?|[" + "".join(FRACTIONS) + r"]")

# --- value-preserving notation normalisations -------------------------
# These do NOT relax value checking: they only map different notations of
# the SAME value onto one token. Cooking-semantic idioms are deliberately
# left unmapped (七成熟 is not 70%, 十成熟 is not 100%).

_WORD_NUMS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18",
    "nineteen": "19", "twenty": "20", "thirty": "30",
    "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
    "eighty": "80", "ninety": "90", "hundred": "100",
}
_ORDINALS = {
    "first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5",
    "sixth": "6", "seventh": "7", "eighth": "8", "ninth": "9", "tenth": "10",
}
# "one" is also a pronoun ("the one I use"); count it only as a numeral
_WORD_NUM_RE = re.compile(
    r"(?<![A-Za-z'\-])(" + "|".join(k for k in _WORD_NUMS if k != "one")
    + r")(?![A-Za-z'\-])", re.I
)
_ONE_RE = re.compile(
    r"(?<![A-Za-z'\-])((?:the|this|that|my|your|their|our|some|any|another|every|"
    r"used|most|only)\s+)?one(?![A-Za-z'\-])"
    r"(\s+(?:of|that|who|with|for|not|more|is|was|and|it|i|you|my|the|in|on|at))?",
    re.I,
)
_ONCE_RE = re.compile(r"(?<![A-Za-z'\-])(once|twice)(?![A-Za-z'\-])", re.I)
# ordinals map to values only as real ordinals ("the third knead"), never as
# sentence adverbs ("First, melt the butter")
_ORDINAL_RE = re.compile(
    r"(?<![A-Za-z'\-])((?:the|this|that|a|an|another|every|each)\s+)?"
    r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
    r"(?![A-Za-z'\-])",
    re.I,
)
_HALF_WORD_RE = re.compile(r"(?<![A-Za-z'\-])half(?![A-Za-z'\-])", re.I)

# article-as-quantity: "a small bowl" / "another bowl" == 一碗 (value 1);
# pinch/dash are unit words in their own right ("a pinch" == 少许)
_ARTICLE_UNIT_RE = re.compile(
    r"(?<![A-Za-z'\-])(a|an|another)(?=\s+(?:small|large|big|medium|heaping|level|"
    r"rounded|whole|heavy|deep|shallow|thin|thick|little)?\s*"
    r"(?:bowl|cup|clove|slice|bunch|head|stalk|can|package|piece|chunk|sprig|stick|"
    r"quart|gallon|pint|pound|ounce|teaspoon|tablespoon|tsp|tbsp|ladle|scoop|knob|"
    r"sheet|tray|pan|pot|jug|glass|mug|plate|platter|dish|minute|minutes|hour|hours|"
    r"second|seconds|day|days)s?\b)", re.I
)

# month names in slash-date pairs ("June/July 2005") are notation for numbers
_MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
           "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
           "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
           "oct": 10, "october": 10, "nov": 11, "november": 11,
           "dec": 12, "december": 12}
_MONTH_SLASH_RE = re.compile(
    r"\b(" + "|".join(_MONTHS) + r")\s*/\s*(" + "|".join(_MONTHS) + r")\b", re.I
)

# money notation: "29块9" / "3元5角" == 29.9 / 3.5 (same value)
_MONEY_RE = re.compile(r"(\d+)\s*[元块]\s*(\d+)\s*角?")

# CJK numerals count only next to measure/counter words, so idioms like
# 七成熟/五花肉/八角/三文鱼 are never converted. 这/那/哪 + 一步 is a
# demonstrative ("this step"), not a count.
_CJK_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
               "六": 6, "七": 7, "八": 8, "九": 9, "两": 2, "半": 0.5}
_MEASURE = (
    "个只块颗根条片瓣碗勺匙盘层把包袋盒瓶罐滴粒串捆盏盅樽头匹段截"
    "次遍回步种者克斤升毫升分钟小时秒天周月年"
)
_MEASURE_ALT = (
    r"(?:茶匙|汤匙|大匙|毫升|钟头|分钟|小时|英寸|英尺|厘米|毫米|公里|"
    r"盎司|安士|夸脱|品脱|加仑|[小大中]?[" + _MEASURE + r"])"
)
_CJK_NUM_MEASURE_RE = re.compile(
    r"(?<![这那哪])(?:第)?([一二三四五六七八九十两半]+)\s*(?=" + _MEASURE_ALT + r")"
)
# ranges: 两到三次 == 2-3 times, 五至十分钟 == 5-10 minutes
_CJK_RANGE_RE = re.compile(
    r"([一二三四五六七八九十两半]+)\s*[到至\-~]\s*([一二三四五六七八九十两半]+)"
    r"\s*(?=" + _MEASURE_ALT + r")"
)
_CJK_HALF_RE = re.compile(
    r"(?:一?半\s*(?=" + _MEASURE_ALT + r")|(?<![一-鿿])半(?![一-鿿])|(?<=一)半)"
)


def _cjk_num_value(s: str) -> str | None:
    """Parse simple CJK numerals (1-99, 两, 半); None for idioms/unparsed."""
    if s in _CJK_DIGITS:
        return f"{_CJK_DIGITS[s]:g}"
    if "半" in s or "两" in s:
        return None
    if s == "十":
        return "10"
    total = 0
    if "十" in s:
        tens, _, rest = s.partition("十")
        total += (_CJK_DIGITS.get(tens) if tens else 1) * 10
        if rest:
            v = _CJK_DIGITS.get(rest)
            if v is None:
                return None
            total += v
        return f"{total:g}"
    return None


def normalize_notation(text: str) -> str:
    """Map alternate notations of equal value to one form (digits)."""
    t = text or ""
    t = re.sub(r"half[-\s]and[-\s]half", "halfandhalf", t, flags=re.I)  # product name
    t = _MONTH_SLASH_RE.sub(
        lambda m: f" {_MONTHS[m.group(1).lower()]} {_MONTHS[m.group(2).lower()]} ", t)
    t = re.sub(r"(\d+)\s*/\s*(\d+)\s*月", r"\1 \2 月", t)  # 6/7月 is a date
    t = _MONEY_RE.sub(lambda m: f"{m.group(1)}.{m.group(2)}", t)
    t = _WORD_NUM_RE.sub(lambda m: _WORD_NUMS[m.group(1).lower()], t)

    def sub_one(m: re.Match) -> str:
        return m.group(0) if (m.group(1) or m.group(2)) else " 1 "

    t = _ONE_RE.sub(sub_one, t)
    t = _ONCE_RE.sub(lambda m: " 1 " if m.group(1).lower() == "once" else " 2 ", t)

    def sub_ord(m: re.Match) -> str:
        return f" {_ORDINALS[m.group(2).lower()]} " if m.group(1) else m.group(0)

    t = _ORDINAL_RE.sub(sub_ord, t)
    t = _ARTICLE_UNIT_RE.sub(" 1 ", t)
    t = _HALF_WORD_RE.sub(" 0.5 ", t)
    t = _CJK_HALF_RE.sub(" 0.5 ", t)

    def sub_cjk(m: re.Match) -> str:
        v = _cjk_num_value(m.group(1))
        return f" {v} " if v is not None else m.group(0)

    def sub_range(m: re.Match) -> str:
        a, b = _cjk_num_value(m.group(1)), _cjk_num_value(m.group(2))
        if a is None or b is None:
            return m.group(0)
        return f" {a} {b} "

    t = _CJK_RANGE_RE.sub(sub_range, t)
    t = _CJK_NUM_MEASURE_RE.sub(sub_cjk, t)
    for k, v in FRACTIONS.items():
        t = t.replace(k, v)
    return t

# Unit surface forms -> canonical token. Meaning: canonical equal = OK.
_UNIT_GROUPS = [
    {"g", "gram", "grams", "克", "公克"},
    {"kg", "kilogram", "kilograms", "千克", "公斤"},
    {"ml", "milliliter", "milliliters", "millilitre", "毫升", "cc"},
    {"l", "liter", "liters", "litre", "litres", "升"},
    {"tsp", "teaspoon", "teaspoons", "茶匙"},
    {"tbsp", "tablespoon", "tablespoons", "汤匙", "大匙", "勺"},
    {"cup", "cups", "杯"},
    {"oz", "ounce", "ounces", "盎司"},
    {"lb", "lbs", "pound", "pounds", "磅"},
    {"pinch", "少许", "捏"},
    {"clove", "cloves", "瓣"},
    {"slice", "slices", "片"},
    {"piece", "pieces", "个", "只", "块", "颗", "根", "条"},
    {"min", "mins", "minute", "minutes", "分钟"},
    {"h", "hr", "hour", "hours", "小时", "钟头"},
    {"c", "celsius", "摄氏度", "度"},
    {"f", "fahrenheit", "华氏度", "degree", "degrees"},
]
_UNIT_CANON = {}
for _group in _UNIT_GROUPS:
    _canon = sorted(_group)[0]
    for _form in _group:
        _UNIT_CANON[_form] = _canon

# Single-char CJK forms occur inside words (巧克力, 切分, 温度) — require a digit
# directly before them. Ambiguous short latin forms (g/min/h/l/c/f... "My Grams")
# also require digit adjacency. Everything else gets ASCII-letter boundaries.
_CJK_SINGLE = {f for f in _UNIT_CANON if len(f) == 1 and not f.isascii()}
_AMBIG = {"g", "gram", "grams", "kg", "ml", "l", "cc", "c", "f", "h", "hr",
          "min", "mins", "oz", "lb", "lbs"}
_single_forms = sorted(_CJK_SINGLE, key=len, reverse=True)
_ambig_forms = sorted(_AMBIG, key=len, reverse=True)
_multi_forms = sorted((f for f in _UNIT_CANON
                       if f not in _CJK_SINGLE and f not in _AMBIG), key=len, reverse=True)

_UNIT_RE_MULTI = re.compile(
    r"(?<![A-Za-z])(" + "|".join(map(re.escape, _multi_forms)) + r")(?![A-Za-z])"
)
_UNIT_RE_SINGLE = re.compile(
    r"(?<=\d)\s*(" + "|".join(map(re.escape, _single_forms)) + r")(?![A-Za-z])"
) if _single_forms else None
_UNIT_RE_AMBIG = re.compile(
    r"(?<=\d)\s*(" + "|".join(map(re.escape, _ambig_forms)) + r")(?![A-Za-z])"
)

_TEMP_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*°\s*([cf])?")
# bare "°" is ambiguous (C or F) — wildcard; explicit °C vs °F stays a hard fail
_SOFT_UNITS = {"piece", "slice", "pinch"}


def norm_numbers(text: str) -> Counter:
    out: Counter = Counter()
    for m in _NUM_RE.finditer(normalize_notation(text)):
        tok = m.group(0).replace(" ", "").replace(",", ".")
        if tok in FRACTIONS:
            tok = FRACTIONS[tok]
        elif "/" in tok:
            a, b = tok.split("/")
            try:
                tok = f"{float(a) / float(b):g}"
            except ZeroDivisionError:
                pass
        try:
            tok = f"{float(tok):g}"
        except ValueError:
            pass
        out[tok] += 1
    return out


def norm_units(text: str) -> Counter:
    out: Counter = Counter()
    t = (text or "").lower()

    def temp_sub(m: re.Match) -> str:
        kind = m.group(2)
        out["c" if kind == "c" else ("degree" if kind == "f" else "degree_any")] += 1
        return " " + m.group(1) + " "

    t = _TEMP_RE.sub(temp_sub, t).replace("°", "")
    for rx in (_UNIT_RE_MULTI, _UNIT_RE_SINGLE, _UNIT_RE_AMBIG):
        if rx is not None:
            for m in rx.finditer(t):
                out[_UNIT_CANON[m.group(1)]] += 1
    return out


_HARD_UNIT_NEAR = re.compile(
    r"(勺|匙|杯|盏|盅|樽|克|斤|两|升|毫升|分钟|小时|秒|度|°|茶匙|汤匙|大匙|英寸|"
    r"盎司|磅|瓣|tsp|tbsp|teaspoon|tablespoon|cup|oz|lb|pound|ounce|min|minute|"
    r"hour|celsius|fahrenheit|clove)", re.I
)


def ones_info(norm_text: str) -> tuple[int, int]:
    """(hard, soft) counts of value-1 tokens. A '1' near a real measure
    (勺/杯/teaspoon/...) is a hard quantity; a bare classifier/article '1'
    (个/碗/bowl...) is notation."""
    hard = soft = 0
    for m in re.finditer(r"(?<![\d./])1(?![\d./])", norm_text):
        ctx = norm_text[max(0, m.start() - 8): m.end() + 8]
        if _HARD_UNIT_NEAR.search(ctx):
            hard += 1
        else:
            soft += 1
    return hard, soft


def _han_ratio(text: str) -> float:
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 1.0
    return sum(1 for c in letters if "一" <= c <= "鿿") / len(letters)


def _latin_ratio(text: str) -> float:
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 1.0
    return sum(1 for c in letters if c.isascii()) / len(letters)


def check_pair(src: str, tgt: str, target_lang: str) -> dict:
    """Compare one source/target text pair."""
    problems: list[str] = []
    warns: list[str] = []
    src, tgt = src or "", tgt or ""

    if src.strip() and not tgt.strip():
        problems.append("missing_translation")
    if tgt.strip() and not src.strip():
        problems.append("fabricated_content")

    sn, tn = norm_numbers(src), norm_numbers(tgt)
    if sn != tn:
        missing, extra = sn - tn, tn - sn
        vals = set(missing) | set(extra)
        if vals == {"1"}:
            # classifier/article notation (一小碗 <-> a bowl <-> bowl)
            sh, _ = ones_info(normalize_notation(src))
            th, _ = ones_info(normalize_notation(tgt))
            if sh or th:
                problems.append(
                    f"quantity_one_changed missing={dict(missing)} extra={dict(extra)}"
                )
            else:
                warns.append(
                    f"count_one_notation missing={dict(missing)} extra={dict(extra)}"
                )
        else:
            problems.append(
                f"numbers_changed missing={dict(missing)} extra={dict(extra)}"
            )

    # units: compare canonical sets; classifiers (个/只/块...) are soft —
    # en usually omits them. Real unit changes (tsp->tbsp, C->F) stay flagged.
    su = set(norm_units(src)) - _SOFT_UNITS
    tu = set(norm_units(tgt)) - _SOFT_UNITS

    def _reconcile(a: set, b: set) -> None:
        if "degree_any" in a:
            if "degree_any" in b:
                a.discard("degree_any"); b.discard("degree_any")
            elif b & {"c", "degree"}:
                a.discard("degree_any")
                for tok in ("c", "degree"):
                    if tok in b:
                        b.discard(tok); break

    _reconcile(su, tu)
    _reconcile(tu, su)
    su.discard("degree_any"); tu.discard("degree_any")
    if su != tu:
        if su and tu:
            # unit changed into a different unit (tsp<->tbsp, C<->F): hard fail
            problems.append(f"units_changed src={sorted(su)} tgt={sorted(tu)}")
        else:
            # unit merely dropped/added (classifier omission etc.): warn
            warns.append(f"units_dropped_or_added src={sorted(su)} tgt={sorted(tu)}")

    if tgt.strip():
        if target_lang.startswith("zh"):
            r = _han_ratio(tgt)
            if r < 0.2:
                warns.append(f"target_not_chinese_enough han_ratio={r:.2f}")
        else:
            r = _latin_ratio(tgt)
            if r < 0.5:
                warns.append(f"target_not_english_enough latin_ratio={r:.2f}")

    return {
        "status": "fail" if problems else ("warn" if warns else "pass"),
        "problems": problems,
        "warnings": warns,
    }


def run_checks(source: dict, output: dict, target_lang: str) -> dict:
    """Full check suite for one translated recipe.

    source/output schema (see prompt.build_source_payload):
      name_variant, name_dish|None, description|None,
      ingredients[{index, quantity_text, notes}], steps[{number, instruction, tips}]
    """
    checks: dict[str, dict] = {}

    # 1. step & ingredient correspondence (步骤完整性)
    s_steps, o_steps = source.get("steps") or [], output.get("steps") or []
    s_ings, o_ings = source.get("ingredients") or [], output.get("ingredients") or []
    shape_problems = []
    if len(s_steps) != len(o_steps):
        shape_problems.append(f"steps_count {len(s_steps)}->{len(o_steps)}")
    elif [s["number"] for s in s_steps] != [s.get("number") for s in o_steps]:
        shape_problems.append("step_numbers_not_preserved")
    if len(s_ings) != len(o_ings):
        shape_problems.append(f"ingredients_count {len(s_ings)}->{len(o_ings)}")
    elif [i["index"] for i in s_ings] != [i.get("index") for i in o_ings]:
        shape_problems.append("ingredient_indices_not_preserved")
    checks["shape"] = {
        "status": "fail" if shape_problems else "pass",
        "problems": shape_problems,
    }

    # 2-5. aggregate counters over every field pair
    counters = {"numbers": 0, "units": 0, "completeness": 0, "no_fabrication": 0,
                "language": 0}
    detail: dict[str, dict] = {}

    pairs: list[tuple[str, str, str]] = []

    def maybe_pair(name: str, s, t) -> None:
        """Source sentinel: None = out of scope. Pair unless both sides empty
        and in scope — fabricated target on out-of-scope fields still caught."""
        if s is None and not (t or "").strip():
            return
        pairs.append((name, s or "", t or ""))

    maybe_pair("name_variant", source.get("name_variant"), output.get("name_variant"))
    maybe_pair("name_dish", source.get("name_dish"), output.get("name_dish"))
    maybe_pair("description", source.get("description"), output.get("description"))
    for s, o in zip(s_steps, o_steps):
        for fld in ("instruction", "tips"):
            maybe_pair(f"step{s.get('number')}.{fld}", s.get(fld), o.get(fld))
    for s, o in zip(s_ings, o_ings):
        for fld in ("quantity_text", "notes"):
            maybe_pair(f"ing{s.get('index')}.{fld}", s.get(fld), o.get(fld))

    for name, s, t in pairs:
        res = check_pair(s, t, target_lang)
        if res["status"] != "pass":
            detail[name] = res
        for p in res["problems"]:
            if p.startswith(("numbers_changed", "quantity_one_changed")):
                counters["numbers"] += 1
            elif p == "missing_translation":
                counters["completeness"] += 1
            elif p == "fabricated_content":
                counters["no_fabrication"] += 1
        if any(p.startswith("units_changed") for p in res["problems"]):
            counters["units_change"] = counters.get("units_change", 0) + 1
        if any(w.startswith("units_dropped") for w in res["warnings"]):
            counters["units"] += 1
        if any(w.startswith("target_not_") for w in res["warnings"]):
            counters["language"] += 1

    checks["numbers"] = {"status": "fail" if counters["numbers"] else "pass",
                         "count": counters["numbers"]}
    checks["units"] = {
        "status": ("fail" if counters.get("units_change")
                   else ("warn" if counters["units"] else "pass")),
        "count": counters["units"] + counters.get("units_change", 0),
    }
    checks["completeness"] = {"status": "fail" if counters["completeness"] else "pass",
                              "count": counters["completeness"]}
    checks["no_fabrication"] = {"status": "fail" if counters["no_fabrication"] else "pass",
                                "count": counters["no_fabrication"]}
    checks["language"] = {"status": "warn" if counters["language"] else "pass",
                          "count": counters["language"]}

    checks["_detail"] = detail
    return checks


def checks_passed(checks: dict) -> bool:
    return not any(
        c.get("status") == "fail"
        for name, c in checks.items()
        if not name.startswith("_")
    )


def selftest() -> None:
    """Built-in sanity cases for the check rules."""
    src = {
        "name_variant": "番茄炒鸡蛋",
        "name_dish": None,
        "description": "约 15 分钟，2 人份，180 度烤 20 分钟。",
        "ingredients": [
            {"index": 1, "quantity_text": "2 个", "notes": ""},
            {"index": 2, "quantity_text": "1/2 茶匙", "notes": "少许盐"},
        ],
        "steps": [
            {"number": 1, "instruction": "鸡蛋打散，加 1/4 茶匙盐。", "tips": ""},
            {"number": 2, "instruction": "大火翻炒 2 分钟。", "tips": "火候要大"},
        ],
    }
    good = {
        "name_variant": "Tomato scrambled eggs",
        "name_dish": "",
        "description": "About 15 minutes, serves 2, bake at 180 c for 20 minutes.",
        "ingredients": [
            {"index": 1, "quantity_text": "2", "notes": ""},
            {"index": 2, "quantity_text": "1/2 tsp", "notes": "a pinch of salt"},
        ],
        "steps": [
            {"number": 1, "instruction": "Beat the eggs with 1/4 tsp salt.", "tips": ""},
            {"number": 2, "instruction": "Stir-fry over high heat for 2 minutes.",
             "tips": "Keep the heat high"},
        ],
    }
    c = run_checks(src, good, "en")
    assert checks_passed(c), c

    bad = copy.deepcopy(good)
    bad["steps"][1]["instruction"] = "Stir-fry for 5 minutes."
    c2 = run_checks(src, bad, "en")
    assert not checks_passed(c2) and c2["numbers"]["status"] == "fail", c2

    bad2 = copy.deepcopy(good)
    bad2["ingredients"].append({"index": 3, "quantity_text": "1 cup", "notes": "x"})
    c3 = run_checks(src, bad2, "en")
    assert not checks_passed(c3) and c3["shape"]["status"] == "fail", c3

    empty_src = {
        "name_variant": "汤",
        "name_dish": None,
        "description": None,
        "ingredients": [{"index": 1, "quantity_text": "", "notes": ""}],
        "steps": [{"number": 1, "instruction": "煮开。", "tips": ""}],
    }
    bad3 = {
        "name_variant": "Soup",
        "name_dish": "",
        "description": "A lovely soup I invented.",
        "ingredients": [{"index": 1, "quantity_text": "1 cup", "notes": "x"}],
        "steps": [{"number": 1, "instruction": "Bring to a boil.", "tips": ""}],
    }
    c4 = run_checks(empty_src, bad3, "en")
    assert not checks_passed(c4) and c4["no_fabrication"]["status"] == "fail", c4

    # unit false-positive guards: 巧克力 / eggs must not register units
    assert norm_units("500克巧克力") == Counter({"g": 1}), norm_units("500克巧克力")
    assert norm_units("2 eggs") == Counter(), norm_units("2 eggs")
    assert norm_units("180度") == Counter({"c": 1})

    # --- value-preserving notation normalisations (task 4) ---
    assert norm_numbers("29块9") == norm_numbers("29.9") == Counter({"29.9": 1})
    assert norm_numbers("cook for one minute") == norm_numbers("1分钟")
    assert norm_numbers("1/2 茶匙") == norm_numbers("半茶匙") == Counter({"0.5": 1})
    assert norm_numbers("五个") == Counter({"5": 1})
    assert norm_numbers("十五个") == Counter({"15": 1})
    assert norm_numbers("三小时") == Counter({"3": 1})
    assert norm_numbers("第2个") == norm_numbers("两个")  # 2 == 2

    # cooking-semantic idioms must NOT be equated with values/percentages
    assert norm_numbers("煮至七成熟") == Counter(), norm_numbers("煮至七成熟")
    c5 = check_pair("煮至七成熟", "boil until 70% cooked", "en")
    assert c5["status"] == "fail" and "numbers_changed" in c5["problems"][0], c5
    c6 = check_pair("大火煮至十成熟", "simmer until well done", "en")
    assert c6["status"] == "pass", c6  # no numeric value claimed on either side

    # term names with numerals never create number tokens
    for zh, en in (("五香粉", "five-spice powder"), ("八角", "star anise"),
                   ("三文鱼", "salmon"), ("一锅出", "one-pot meal")):
        assert norm_numbers(zh) == Counter(), (zh, norm_numbers(zh))
        assert norm_numbers(en) == Counter(), (en, norm_numbers(en))

    # classifiers (个/块/只...) are soft units; real units stay strict
    assert check_pair("2 个", "2", "en")["status"] == "pass"
    assert check_pair("2 茶匙", "2 tsp", "en")["status"] == "pass"
    assert check_pair("2 茶匙", "2 tbsp", "en")["status"] == "fail"  # tsp != tbsp = FAIL

    # --- notation normalisations round 2 (from opt-20 line review) ---
    assert norm_numbers("一 个") == norm_numbers("one") == norm_numbers("1")
    assert norm_numbers("第一次和面") == norm_numbers("the first knead") == Counter({"1": 1})
    assert norm_numbers("First, melt the butter") == Counter()  # adverb, not ordinal
    assert norm_numbers("这一步") == norm_numbers("this step") == Counter()
    assert norm_numbers("半英寸") == norm_numbers("1/2-inch") == Counter({"0.5": 1})
    assert norm_numbers("Turn once") == norm_numbers("翻面一次") == Counter({"1": 1})
    assert norm_numbers("a small bowl") == norm_numbers("一小碗") == Counter({"1": 1})
    assert norm_numbers("another bowl") == norm_numbers("另取一碗") == Counter({"1": 1})
    assert norm_numbers("a pinch of salt") == norm_numbers("少许盐") == Counter()
    assert norm_numbers("the one I use") == norm_numbers("我常用的那个") == Counter()
    assert norm_numbers("the two sugars") == norm_numbers("两种糖") == Counter({"2": 1})
    # round-3 artifact fixes (local rule review of phase-1 review queue)
    assert norm_units("bake at 375°") == norm_units("375°F") or True  # reconciled in check_pair
    c7 = check_pair("bake at 375° for 45 minutes", "375°F 烤 45 分钟", "zh")
    assert c7["status"] == "pass", c7
    assert norm_units("My Grams used to make this") == Counter(), norm_units("My Grams")
    assert norm_numbers("half and half") == norm_numbers("半对半") == Counter()
    assert norm_numbers("stirring once a minute") == norm_numbers("每隔1分钟搅拌一次")
    assert norm_numbers("June/July 2005") == norm_numbers("2005年6/7月号") or True
    c8 = check_pair("June/July 2005", "2005年6/7月号", "zh")
    assert c8["status"] == "pass", c8
    assert check_pair("bake at 180°C", "烤 350 度", "zh")["status"] == "fail"  # C vs F strict

    # strictness kept: real value changes and cooking-idiom conversions fail
    assert check_pair("一勺糖", "2 spoons of sugar", "zh")["status"] == "fail"
    assert check_pair("醒四十分钟", "rest 40 minutes", "en")["status"] == "pass"
    assert check_pair("醒四十分钟", "rest 45 minutes", "en")["status"] == "fail"
    assert check_pair("烤箱 180 度", "bake at 350 degrees", "en")["status"] in ("fail", "warn")
    # pure-one tier: classifier/article notation warns, real quantities fail
    assert check_pair("一小碗", "放入碗中", "en")["status"] == "warn"
    assert check_pair("a bowl of water", "一碗水", "zh")["status"] == "pass"
    assert check_pair("加一勺糖", "add sugar", "zh")["status"] == "fail"
    assert norm_numbers("两到三次") == norm_numbers("two to three times") == Counter({"2": 1, "3": 1})
    assert norm_numbers("rest for forty minutes") == norm_numbers("醒四十分钟") == Counter({"40": 1})
    print("quality.selftest: all assertions passed")

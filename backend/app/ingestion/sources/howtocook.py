"""HowToCook (程序员做饭指南) source adapter.

Parses the markdown recipe format from the HowToCook open-source project.
Repository: https://github.com/Anduin2017/HowToCook
License: Unlicense
"""
from __future__ import annotations

import hashlib
import subprocess
import re
from pathlib import Path
from typing import Optional

from backend.app.ingestion.models import (
    NormalizedIngredient,
    NormalizedIngredientStatus,
    NormalizedRecipe,
    NormalizedStep,
    ParsedIngredientLine,
    ParsedRecipe,
    ParsedStep,
    RawRecipe,
)

from .howtocook_equipment import split_requirements, method_equipment, _OPTIONAL

# Star characters used for difficulty ratings
_STAR = "★"
# Pattern: ## 必备原料和工具 / ## 计算 / ## 操作 etc.
_SECTION_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)
# Pattern: ### sub-section
_SUBSECTION_RE = re.compile(r"^###\s+(.+)$", re.MULTILINE)
# Numbered step: "1. instruction"
_STEP_RE = re.compile(r"^\s*(\d+)\.\s+(.+)$", re.MULTILINE)
# Ingredient list item: "- name" or "* name"
_INGREDIENT_RE = re.compile(r"^\s*[-*]\s+(.+)$", re.MULTILINE)
# Quantity in 计算 section: "name = quantity" or "name quantity"
_QTY_RE = re.compile(r"^\s*[-*]\s+(.+?)(?:\s*[=:]\s*|\s+)(.+)$", re.MULTILINE)
# Difficulty stars
_DIFFICULTY_RE = re.compile(r"预估烹饪难度[：:]\s*(★+)")
# Calories
_CALORIES_RE = re.compile(r"预估卡路里[：:]\s*(\d+)")
# Servings — various patterns
_SERVINGS_RE = re.compile(r"(\d+)\s*人份")
_SERVINGS_PERSON_RE = re.compile(r"(\d+)\s*个人")

class HowToCookImporter:
    """Importer for HowToCook markdown recipes."""

    source_id = "howtocook"

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    # Directories that contain actual recipe files
    _RECIPE_DIRS = {"dishes"}

    def discover(self, source_path: Path, revision: str | None = None) -> list[RawRecipe]:
        """Walk the source directory and discover recipe markdown files.

        Only scans recipe subdirectories (dishes/), skipping root-level
        files like README, CODE_OF_CONDUCT, and template directories.
        """
        recipes: list[RawRecipe] = []
        source_path = Path(source_path)

        if revision is None:
            revision = "local"
            if (source_path / ".git").exists():
                revision = subprocess.check_output(
                    ["git", "-C", str(source_path), "rev-parse", "HEAD"], text=True
                ).strip()
        for md_path in sorted(source_path.rglob("*.md")):
            rel = md_path.relative_to(source_path)
            parts = rel.parts

            # Only include files under known recipe directories
            if not parts or parts[0] not in self._RECIPE_DIRS:
                continue

            # Skip template directory
            if "template" in parts:
                continue

            original = md_path.read_bytes()
            content = original.decode("utf-8")
            content_hash = hashlib.sha256(original).hexdigest()[:16]

            raw_title = self._extract_raw_title(content)
            if not raw_title:
                continue

            # Must have a recipe section to be a real recipe
            sections = self._split_sections(content)
            if "必备原料和工具" not in sections and "操作" not in sections:
                continue

            recipes.append(RawRecipe(
                source_id=self.source_id,
                source_revision=revision,
                source_path=str(rel),
                raw_title=raw_title,
                raw_content=content,
                content_hash=content_hash,
                raw_sections=sections,
            ))

        return recipes

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def parse(self, raw: RawRecipe) -> Optional[ParsedRecipe]:
        """Parse a RawRecipe into structured ParsedRecipe.

        Returns None if the file doesn't look like a recipe.
        """
        content = raw.raw_content
        sections = raw.raw_sections

        # Title: strip "的做法" suffix
        title = raw.raw_title
        title = re.sub(r"的做法$", "", title).strip()
        if not title:
            return None

        # Ingredients from 必备原料和工具 section
        ingredient_lines: list[ParsedIngredientLine] = []
        ingredients_section = sections.get("必备原料和工具", "")
        requirements = []
        for value, group, tools in split_requirements(ingredients_section, self._EQUIPMENT_ONLY):
            if tools:
                requirements.extend(tools)
            else:
                ingredient_lines.extend(self._parse_ingredient_names(value, group))

        # Quantities from 计算 section — merge into ingredient lines
        calc_section = sections.get("计算", "")
        if calc_section:
            qty_map = self._parse_quantities(calc_section)
            for il in ingredient_lines:
                # Try to find a matching quantity
                for name, qty_text in qty_map.items():
                    if il.name == name:
                        il.quantity_text = qty_text
                        break

        # Steps from 操作 section
        steps: list[ParsedStep] = []
        ops_section = sections.get("操作", "")
        if ops_section:
            steps = self._parse_steps(ops_section)

        # Equipment detection
        cookware = {"wok", "pot", "frying_pan", "saucepan", "oven", "steamer", "microwave",
                    "air_fryer", "rice_cooker", "pressure_cooker", "clay_pot", "steam_oven"}
        if not any(r.equipment_id in cookware for r in requirements):
            requirements.extend(method_equipment(ops_section))
        requirements = list(dict.fromkeys(requirements))
        equipment = list(dict.fromkeys(r.equipment_id for r in requirements))

        # Difficulty
        difficulty_raw = None
        m = _DIFFICULTY_RE.search(content)
        if m:
            difficulty_raw = m.group(1)

        # Calories
        calories_raw = None
        m = _CALORIES_RE.search(content)
        if m:
            calories_raw = m.group(1)

        # Servings
        servings_raw = None
        m = _SERVINGS_RE.search(content)
        if m:
            servings_raw = m.group(1)
        else:
            m = _SERVINGS_PERSON_RE.search(content)
            if m:
                servings_raw = m.group(1)

        # Description — first paragraph after title
        description = self._extract_description(content)

        # Tags from directory path
        tags: list[str] = []
        parts = Path(raw.source_path).parts
        if len(parts) > 1:
            # e.g. dishes/meat_dish/xxx.md → tag "meat_dish"
            tags.append(parts[1]) if parts[0] == "dishes" else None

        return ParsedRecipe(
            title=title,
            ingredient_lines=ingredient_lines,
            steps=steps,
            equipment_lines=equipment,
            equipment_requirements=requirements,
            description=description,
            difficulty_raw=difficulty_raw,
            calories_raw=calories_raw,
            servings_raw=servings_raw,
            tags=tags,
        )

    # ------------------------------------------------------------------
    # Normalization
    # ------------------------------------------------------------------

    def normalize(self, parsed: ParsedRecipe) -> NormalizedRecipe:
        """Convert a ParsedRecipe into a NormalizedRecipe.

        Ingredients remain UNRESOLVED — mapping is done by the pipeline.
        """
        # Difficulty mapping
        difficulty = None
        if parsed.difficulty_raw:
            star_count = parsed.difficulty_raw.count(_STAR)
            if star_count <= 2:
                difficulty = "EASY"
            elif star_count <= 3:
                difficulty = "NORMAL"
            else:
                difficulty = "ADVANCED"

        # Servings
        servings = None
        if parsed.servings_raw:
            try:
                servings = int(parsed.servings_raw)
            except ValueError:
                pass

        # Calories
        calories = None
        if parsed.calories_raw:
            try:
                calories = int(parsed.calories_raw)
            except ValueError:
                pass

        # Ingredients
        ingredients: list[NormalizedIngredient] = []
        for il in parsed.ingredient_lines:
            role = "OPTIONAL" if il.optional_marker else (il.role or "REQUIRED")
            ingredients.append(NormalizedIngredient(
                source_name=il.name,
                role=role,
                source_text=il.source_text,
                role_evidence="source_marker" if il.optional_marker or il.role else "",
                status=NormalizedIngredientStatus.UNRESOLVED,
                quantity_text=il.quantity_text,
            ))

        # Steps
        steps = [
            NormalizedStep(step_number=s.step_number, instruction=s.instruction)
            for s in parsed.steps
        ]

        return NormalizedRecipe(
            source_id=self.source_id,
            source_revision="",  # filled by pipeline
            source_path="",      # filled by pipeline
            content_hash="",     # filled by pipeline
            title=parsed.title,
            ingredients=ingredients,
            steps=steps,
            equipment=parsed.equipment_lines,
            equipment_requirements=parsed.equipment_requirements,
            description=parsed.description,
            difficulty=difficulty,
            servings=servings,
            calories=calories,
            tags=parsed.tags,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_raw_title(content: str) -> Optional[str]:
        """Extract the H1 title from markdown content."""
        for line in content.split("\n"):
            line = line.strip()
            if line.startswith("# "):
                return line[2:].strip()
        return None

    @staticmethod
    def _split_sections(content: str) -> dict[str, str]:
        """Split markdown into ## sections."""
        sections: dict[str, str] = {}
        matches = list(_SECTION_RE.finditer(content))
        for i, m in enumerate(matches):
            name = m.group(1).strip()
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
            sections[name] = content[start:end].strip()
        return sections

    # Items that are equipment or meta-info, not ingredients
    _SKIP_ITEMS = {"工具", "原料", "原料:", "备料", "配料", "新鲜绿叶", "小料"}

    # Equipment keywords — if the item is purely equipment, skip it
    _EQUIPMENT_ONLY = {
        # Cookware
        "锅", "炒锅", "平底锅", "厚底锅", "砂锅", "烤箱", "空气炸锅",
        "微波炉", "高压锅", "电饭煲", "蒸锅", "蒸笼", "搅拌机", "料理机",
        "电饭锅", "电饼铛", "电压力锅", "电锅", "小锅", "小奶锅", "深锅",
        "大锅", "煮锅", "厚底煮锅", "宽口平底锅", "不粘平底锅", "平底煎锅",
        "普通的炒锅", "能放进微波炉的容器",
        # Cutting/prep tools
        "刀", "菜刀", "水果刀", "剪刀", "砧板", "案板", "削皮刀", "小刀",
        "餐刀", "刮刀", "烘焙刮刀", "刨丝器", "蒜臼", "小斧头",
        # Measuring
        "量杯", "量勺", "秤", "电子秤", "克数称", "克称", "厨房秤",
        "量酒器",
        # Containers
        "碗", "盘", "盆", "杯子", "容器", "碟子", "圆碟子", "蘸料碟",
        "不锈钢碗", "蒸鱼盘", "大不锈钢碗", "耐热碗", "耐热盘",
        "中号玻璃碗", "家庭小陶瓷碗",
        # Wrapping/paper
        "保鲜膜", "锡纸", "锡纸盘", "油纸", "烘焙纸", "密封袋", "铝箔纸",
        "硅油纸", "烘焙油纸", "吸油纸", "厨房纸", "消毒纱布",
        # Baking tools
        "擀面杖", "筛网", "过滤网", "打蛋器", "电动打蛋器", "滤网",
        "手动压汁器", "冰淇淋模具", "烤盘", "烤架", "烤网",
        "金属蛋糕模具", "雪花酥/牛轧糖模具", "铝合金阳极模具",
        "硅油纸或模具", "披萨石", "蒸笼垫",
        # Cooking utensils
        "漏勺", "锅铲", "汤勺", "笊篱", "刷子", "夹子", "筷子", "铲子",
        "防烫盘夹", "一次性手套", "手套", "隔热手套", "家庭铁勺子",
        "吧勺", "搅拌棒", "研杵", "打蛋器或筷子",
        # Appliances
        "面包机", "轻食机", "榨汁机", "料理搅拌机", "粉碎机", "调理机/果汁机",
        # Misc tools
        "厨房用夹", "厨房用温度计", "定时器", "计时器", "打火机",
        "蒸架", "蒸篦子", "烧烤炉",
        # Containers with descriptions
        "一个容量在 600 毫升以上且直径小深度深的容器",
        "大约 20cm × 15cm 的耐热方形容器",
        "一个装成品的容器", "干净密封玻璃或陶瓷容器",
        "模具或碗", "直径 30cm 以上的盆", "洗菜盆",
        "直径 18cm 的小锅", "深一点的小铁盆",
        "32 厘米以上的炒锅一个(锅太小难炒",
        "厚底煮锅+严丝合缝的锅盖",
        # Bar tools
        "雪克杯", "调酒杯", "海波杯", "利口酒杯", "大号的玻璃杯",
        "高球杯", "吸管",
        # Other
        "布", "港式奶茶过滤袋", "过滤豆浆渣的纱布一块",
        "搅拌工具", "带刻度容器", "两个塑料簸箕",
        "袋子", "密封袋",
        # Single-recipe equipment items
        "铁锅", "塑料盘或塑料盆", "搅拌器",
        "100°c 沸水锅", "30°c 温水锅", "放得下玉米的锅",
        "100°C 沸水锅", "30°C 温水锅",
        "蒸鱼盘子", "分可控火候微波炉或不可控火候微波炉",
        "保鲜膜或微波炉专用盖", "可密封容器", "砂锅或深汤锅",
    }

    # Suffix patterns for equipment (e.g. "菜刀一个", "笊篱一个")
    _EQUIPMENT_SUFFIX_RE = re.compile(r"^(.+?)(?:一个|一把|一只|一副|一个)$")

    # Patterns that indicate non-ingredient text
    _NOTE_PATTERNS = [
        re.compile(r"^注[：:]"),          # "注：..."
        re.compile(r"^可选[：:]"),         # "可选：罗勒碎"
        re.compile(r"^如果"),             # "如果有可能..."
        re.compile(r"^\[.*\]$"),          # "[蔗糖糖浆]"
    ]

    # Quantity patterns to strip from ingredient names
    _QTY_UNITS = (
        r"(?:g|ml|kg|l|个|只|条|根|片|块|勺|碗|盘|颗|把|棵|斤|两|克|毫升|升|大卡|卡|千卡|瓣|段|根|双|包|袋|盒|瓶|罐|根|条)"
    )
    _QTY_TRAILING_RE = re.compile(
        r"^(.+?)\s+[\d.]+(?:\s*[-~]\s*[\d.]+)?\s*" + _QTY_UNITS + r"*\s*$"
    )
    _QTY_COLON_RE = re.compile(
        r"^(.+?)\s*[:：=]\s*[\d.]+\s*" + _QTY_UNITS + r"*\s*$"
    )
    _QTY_NOSPACE_RE = re.compile(
        r"^(.+?)[\d.]+\s*" + _QTY_UNITS + r"+\s*$"
    )

    @classmethod
    def _strip_quantity(cls, name: str) -> str:
        """Strip trailing quantity/unit from an ingredient name.

        "五花肉 500g" → "五花肉"
        "高筋面粉：400g" → "高筋面粉"
        "鸡蛋：2 个" → "鸡蛋"
        "龟苓膏粉 25 克" → "龟苓膏粉"
        "小葱 3-4 根" → "小葱"
        "清水2000ml" → "清水"
        """
        # Try colon/equals pattern first (more specific)
        m = cls._QTY_COLON_RE.match(name)
        if m:
            return m.group(1).strip()
        # Try trailing quantity pattern (with optional range)
        m = cls._QTY_TRAILING_RE.match(name)
        if m:
            return m.group(1).strip()
        # Try no-space pattern: "清水2000ml"
        m = cls._QTY_NOSPACE_RE.match(name)
        if m:
            return m.group(1).strip()
        return name

    @classmethod
    def _should_skip_item(cls, name: str) -> bool:
        """Check if an ingredient name should be skipped (equipment, notes, etc.)."""
        if not name:
            return True
        if name in cls._SKIP_ITEMS:
            return True
        # Equipment
        if name in cls._EQUIPMENT_ONLY:
            return True
        eq_match = cls._EQUIPMENT_SUFFIX_RE.match(name)
        if eq_match and eq_match.group(1) in cls._EQUIPMENT_ONLY:
            return True
        # Note patterns
        if any(p.match(name) for p in cls._NOTE_PATTERNS):
            return True
        # Markdown links
        if name.startswith("[") and "](" in name:
            return True
        if name.startswith("[") and name.endswith("]") and "/" not in name:
            return True
        return False

    @classmethod
    def _parse_ingredient_names(cls, raw: str, group: str) -> list[ParsedIngredientLine]:
        optional = bool(_OPTIONAL.search(raw)) or group == "OPTIONAL"
        name = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)
        name = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", name)
        name = re.sub(r"[（(][^）)]*[）)]", "", name).replace("`", "").replace("**", "")
        name = re.sub(r"^可选[：:]\s*", "", name).strip("。，、；：: ")
        # Preserve the source line, including qualifications and alternatives, for review.
        # When alternatives are named, this variant uses the first stated ingredient.
        name = re.split(r"\s+or\s+|\s+或\s+|\s+/\s+|(?<=[一-鿿])/(?=[一-鿿])", name)[0]
        name = re.sub(r"^[\d.]+\s*(?:ml|kg|g|克|毫升|个|只|袋|颗|根|条|把)\s*", "", name)
        items = []
        for part in re.split(r"、| \+ |，", name):
            part = cls._strip_quantity(part.strip())
            if not part or part in cls._SKIP_ITEMS or any(p.match(part) for p in cls._NOTE_PATTERNS):
                continue
            # A compound line can also contain recognised utensils. Preserve them in
            # split_requirements rather than classifying an unknown object as food.
            items.append(ParsedIngredientLine(
                name=part, source_text=raw, optional_marker=optional, role=group or None,
                quantity_text=raw if re.search(r"\d", raw) else None,
            ))
        return items

    @staticmethod
    def _parse_quantities(text: str) -> dict[str, str]:
        """Parse quantities from the 计算 section.

        Returns {ingredient_name: quantity_text}.
        """
        qty_map: dict[str, str] = {}
        for m in _QTY_RE.finditer(text):
            name = m.group(1).strip()
            qty = m.group(2).strip()
            # Clean up the quantity — remove "= " prefix
            qty = re.sub(r"^=\s*", "", qty)
            if name and qty:
                qty_map[name] = qty
        return qty_map

    @staticmethod
    def _parse_steps(text: str) -> list[ParsedStep]:
        """Parse numbered steps from the 操作 section.

        Handles ### sub-sections by merging all steps into one sequence.
        """
        steps: list[ParsedStep] = []
        step_num = 0

        for m in _STEP_RE.finditer(text):
            step_num += 1
            instruction = m.group(2).strip()
            # Remove trailing period/punctuation from HowToCook format
            instruction = instruction.rstrip("。. ").strip()
            if instruction:
                steps.append(ParsedStep(
                    step_number=step_num,
                    instruction=instruction,
                ))

        return steps

    @staticmethod
    def _extract_description(content: str) -> str:
        """Extract the first paragraph after the title as description."""
        lines = content.split("\n")
        desc_lines: list[str] = []
        past_title = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("# "):
                past_title = True
                continue
            if not past_title:
                continue
            if not stripped:
                if desc_lines:
                    break
                continue
            if stripped.startswith("##"):
                break
            # Skip metadata lines
            if "预估" in stripped:
                continue
            desc_lines.append(stripped)
        return " ".join(desc_lines).strip()

"""Equipment explicitly listed by HowToCook; preserve alternatives as one group."""
from __future__ import annotations

import hashlib
import re

from backend.app.ingestion.models import EquipmentRequirement

# The first spelling is a display name for newly introduced equipment.
_EQUIPMENT_NAMES = {
    "cocktail_shaker": ("雪克杯", "摇酒器"),
    "sealed_container": ("可密封容器", "密封容器", "干净密封玻璃或陶瓷容器"),
    "wok": ("炒锅", "普通的炒锅", "铁锅", "油锅"),
    "pot": ("锅", "普通锅", "炖锅", "煮锅", "大锅", "小锅"),
    "saucepan": ("汤锅", "奶锅", "小奶锅", "深汤锅", "深锅", "炖煮锅"),
    "clay_pot": ("砂锅", "瓦罐"),
    "frying_pan": ("平底锅", "宽口平底锅", "不粘平底锅", "平底煎锅"),
    "oven": ("烤箱",), "open_flame": ("明火",),
    "air_fryer": ("空气炸锅",), "microwave": ("微波炉",),
    "steamer": ("蒸锅", "蒸笼"), "steam_oven": ("电蒸炉", "蒸箱"),
    "pressure_cooker": ("高压锅", "压力锅", "电压力锅"),
    "rice_cooker": ("电饭煲", "电饭锅"), "blender": ("搅拌机", "调理机", "料理搅拌机"),
    "food_processor": ("料理机",), "juicer": ("榨汁机", "果汁机"),
    "citrus_press": ("压汁器", "手动压汁器"),
    "induction_stove": ("电磁炉",), "gas_stove": ("灶台", "燃气灶"),
    "whisk": ("打蛋器", "手动打蛋器"), "hand_mixer": ("电动打蛋器",),
    "knife": ("刀", "菜刀", "小刀"), "chopping_board": ("砧板", "案板"),
    "bowl": ("碗", "大碗"), "plate": ("盘", "盘子"), "mixing_bowl": ("盆",),
    "rolling_pin": ("擀面杖",), "spoon": ("汤匙", "汤勺"), "chopsticks": ("筷子",),
    "baking_sheet": ("烤盘",), "foil": ("锡纸", "铝箔纸"), "plastic_wrap": ("保鲜膜",),
}
_BY_NAME = {name: key for key, names in _EQUIPMENT_NAMES.items() for name in names}
_GROUPS = {
    "主料": "CORE", "主食材": "CORE", "辅料": "REQUIRED", "副食材": "REQUIRED",
    "调料": "SEASONING", "调味料": "SEASONING", "其他调味料": "SEASONING",
    "可选材料": "OPTIONAL", "可选原料": "OPTIONAL", "可额外添加的材料": "OPTIONAL",
    "装饰": "GARNISH", "点缀": "GARNISH", "工具": "TOOL", "设备": "TOOL",
    "必备工具": "TOOL", "所必要的工具": "TOOL", "可选工具": "OPTIONAL_TOOL",
    "必需": "REQUIRED", "必备": "REQUIRED", "必须材料": "REQUIRED",
    "原料": "", "材料": "", "所需原料": "", "配料": "", "备料": "", "小料": "",
}
_OPTIONAL = re.compile(r"可选|可以不[放加]|可不[放加]|可省略|按需添加|根据喜好添加")


def split_requirements(text: str, known_tools: set[str]):
    """Yield (literal item, source context, tool requirements) in document order."""
    section = ""
    list_group = None
    for line in text.splitlines():
        stripped = line.strip()
        m = re.match(r"^(?:(?:[-*+]\s+)|(?:#{2,5}\s+))?(.*?)\s*$", stripped)
        value = m[1].replace("**", "").strip()
        bullet = bool(re.match(r"^[-*+]\s+", stripped))
        indent = len(line.expandtabs()) - len(line.expandtabs().lstrip())
        if list_group and indent <= list_group[0] and bullet:
            list_group = None
        name = value.rstrip("：:").strip()
        if name in _GROUPS:
            if bullet:
                list_group = (indent, _GROUPS[name])
            else:
                section = _GROUPS[name]
                list_group = None
            continue
        if not bullet:
            continue
        group = list_group[1] if list_group else section
        heading = re.match(r"^([^：:]+)[：:]\s*(.+)", value)
        if heading and heading[1] in _GROUPS:
            group, value = _GROUPS[heading[1]], heading[2]
        cleaned = re.sub(r"[（(][^）)]*[）)]", "", value).strip("。，、；：: ")
        cleaned = re.sub(r"(一[个把只副])$", "", cleaned)
        parts = [v.strip() for v in re.split(r"或者|或|/|\bor\b", cleaned)]
        is_tool = group.endswith("TOOL") or all(p in known_tools or p in _BY_NAME for p in parts)
        tools = []
        if is_tool and cleaned:
            relation = "PREFERRED" if group == "OPTIONAL_TOOL" or _OPTIONAL.search(value) else "REQUIRED"
            key = "or-" + hashlib.sha256(cleaned.encode()).hexdigest()[:12] if len(parts) > 1 else None
            for part in dict.fromkeys(parts):
                if not part:
                    continue
                # Preserve uncommon named tools (also covers specialised moulds and vessels).
                tool_id = _BY_NAME.get(part) or "tool_" + hashlib.sha256(part.encode()).hexdigest()[:16]
                display = _EQUIPMENT_NAMES[tool_id][0] if tool_id in _EQUIPMENT_NAMES else part
                tools.append(EquipmentRequirement(tool_id, display, relation, key))
        yield value, group, tools


def method_equipment(operations: str) -> list[EquipmentRequirement]:
    """Fallback for recipes with no explicit cookware. Ignore explanatory appendices."""
    methods = (("air_fryer", "空气炸锅"), ("microwave", "微波炉"), ("oven", "烤箱"),
               ("pressure_cooker", "高压锅"), ("rice_cooker", "电饭煲"), ("steamer", "蒸锅"),
               ("frying_pan", "平底锅"), ("wok", "炒锅"))
    found = [EquipmentRequirement(key, name) for key, name in methods if name in operations]
    if not found and "锅" in operations:
        if "炒" in operations:
            found.append(EquipmentRequirement("wok", "炒锅"))
        else:
            found.append(EquipmentRequirement("pot", "锅"))
    return found

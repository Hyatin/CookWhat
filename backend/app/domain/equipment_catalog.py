"""Equipment presentation and conservative compatibility with imported requirements."""
import json
from pathlib import Path

from backend.app.domain.localization import resolve_name

MAPPING = Path(__file__).resolve().parents[3] / "data/mappings/kitchen_equipment.json"


class EquipmentCatalog:
    def __init__(self, equipment):
        self.raw = {item.id: item.names for item in equipment}
        data = json.loads(MAPPING.read_text())
        self.categories = data["categories"]
        self.items = data["items"]
        self.aliases = {key: value for key, value in data["aliases"].items() if key in self.raw}
        self.composites = {key: ids for key, ids in data["composites"].items() if key in self.raw}
        self.conditions = {key: values for key, values in data["conditions"].items() if key in self.raw}
        self.specifications = {}
        for key, (base, zh, en, requirements) in data["specifications"].items():
            legacy = [item for item in requirements if item in self.raw]
            complete_setup = [item for item, info in self.conditions.items() if info[0] == key]
            if legacy or len(complete_setup) == 2:
                self.specifications[key] = (base, zh, en, legacy + complete_setup)
        self.spec_by_legacy = {
            legacy: key for key, (_, _, _, requirements) in self.specifications.items() for legacy in requirements
        }
        hidden = self.aliases.keys() | self.composites.keys() | self.spec_by_legacy.keys()
        active = self.raw.keys() - hidden | set(self.aliases.values()) | {
            row[0] for row in self.specifications.values()
        }
        self.canonical = {key: row for key, row in self.items.items() if key in active}
        for key in sorted(active - self.canonical.keys()):
            names = self.raw[key]
            self.canonical[key] = ["specialty", resolve_name(names, "zh-CN", key), resolve_name(names, "en", key)]

    def valid(self, ids):
        return set(ids) <= self.raw.keys() | self.canonical.keys() | self.specifications.keys()

    def selection(self, ids):
        """Project old saved IDs into the new editor without throwing away evidence."""
        selected = set(ids)
        for legacy, canonical in self.aliases.items():
            if legacy in selected:
                selected.remove(legacy)
                selected.add(canonical)
        for legacy, requirements in self.composites.items():
            if legacy in selected:
                selected.remove(legacy)
                selected.update(requirements)
        for key, (_, _, _, requirements) in self.specifications.items():
            legacy = selected.intersection(requirements)
            if legacy and (not any(item in self.conditions for item in legacy) or legacy == set(requirements)):
                selected.difference_update(requirements)
                selected.add(key)
        return sorted(selected)

    def expand(self, ids):
        """A generic tool never satisfies a dimensional, material or quantity constraint."""
        selected = set(ids)
        expanded = selected.intersection(self.raw)
        normalized = set(self.selection(ids))
        for key, (base, _, _, requirements) in self.specifications.items():
            if key in normalized:
                normalized.add(base)
                expanded.update(requirements)
        expanded.update(normalized.intersection(self.raw))
        expanded.update(legacy for legacy, canonical in self.aliases.items() if canonical in normalized)
        expanded.update(legacy for legacy, parts in self.composites.items() if normalized.issuperset(parts))
        return sorted(expanded)

    def label(self, identifier, locale):
        index = 2 if locale == "en" else 1
        if identifier in self.composites:
            separator = " and " if locale == "en" else "和"
            return separator.join(self.canonical[part][index] for part in self.composites[identifier])
        key = self.spec_by_legacy.get(identifier, identifier)
        if key in self.specifications:
            spec = self.specifications[key]
            detail = spec[index]
            if identifier in self.conditions:
                detail += " · " + self.conditions[identifier][index]
            return f"{self.canonical[spec[0]][index]} · {detail}"
        key = self.aliases.get(identifier, identifier)
        return self.canonical[key][index]

    def choices(self, locale):
        index = 2 if locale == "en" else 1
        items = [
            {"id": key, "name": label, "category": self.categories[category][index - 1]}
            for key, (category, zh, en) in self.canonical.items()
            for label in [en if locale == "en" else zh]
        ]
        for key, (base, zh, en, _) in self.specifications.items():
            items.append({"id": key, "name": en if locale == "en" else zh, "parent": base,
                          "category": self.categories[self.canonical[base][0]][index - 1]})
        for key, (specification, zh, en) in self.conditions.items():
            if specification in self.specifications:
                base = self.specifications[specification][0]
                items.append({
                    "id": key, "name": en if locale == "en" else zh, "parent": base,
                    "category": self.categories[self.canonical[base][0]][index - 1], "legacy_only": True,
                })
        return items

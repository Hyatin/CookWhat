from types import SimpleNamespace
import json

from backend.app.domain.equipment_catalog import EquipmentCatalog, MAPPING


def test_imported_tool_evidence_is_preserved_and_constraints_stay_explicit():
    data = json.loads(MAPPING.read_text())
    legacy = [
        *data["aliases"], *data["composites"], *data["conditions"],
        *(item for spec in data["specifications"].values() for item in spec[3]),
    ]
    equipment = [SimpleNamespace(id=identifier, names=[]) for identifier in {*legacy, *data["items"]}]
    catalog = EquipmentCatalog(equipment)
    for old in legacy:
        assert old in catalog.expand([old])
        assert old in catalog.expand(catalog.selection([old]))
        assert not catalog.label(old, "en").startswith("tool_")
    for spec, (base, _, _, requirements) in data["specifications"].items():
        assert not set(requirements) & set(catalog.expand([base]))
        assert set(requirements) <= set(catalog.expand([spec]))
    assert data["conditions"].keys() <= set(catalog.expand(["two_pots_15cm"]))
    assert data["conditions"].keys().isdisjoint(catalog.expand(["pot"]))
    assert not catalog.valid(["invented_tool"])
    by_id = {option["id"]: option for option in catalog.choices("en")}
    assert by_id["wok_32cm"]["parent"] == "wok"
    assert by_id["tool_5af7b6e0c039707b"]["legacy_only"] is True
    assert "tool_48918e2294ba9c61" not in by_id


def test_legacy_composite_requires_both_tools():
    catalog = EquipmentCatalog([
        SimpleNamespace(id=item, names=[]) for item in ("knife", "chopping_board", "tool_d71939db6ad0c77c")
    ])
    assert catalog.expand(["knife"]) == ["knife"]
    assert "tool_d71939db6ad0c77c" in catalog.expand(["chopping_board", "knife"])

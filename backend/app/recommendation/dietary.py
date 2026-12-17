"""Conservative ingredient-exclusion relationships, independent of availability matching."""

# Named composition, or a plausible named source that warrants precautionary exclusion.
# These edges say nothing about the ingredients of another product or cross-contact.
EXCLUSION_LINKS = {
    "milk": frozenset({"whole_milk", "cream", "淡奶油", "butter", "unsalted_butter",
                       "cheese", "parmesan", "mozzarella", "cheddar", "yogurt", "plain_yogurt", "paneer"}),
    "fish": frozenset({"fish_sauce", "fish_stock"}),
    "sesame": frozenset({"sesame_oil", "white_sesame_seed"}),
}


def load_composition_evidence():
    """Load catalog-level risks; a brand label cannot clear a generic food ID."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "data/mappings/allergen_evidence.json"
    evidence = json.loads(path.read_text())
    if evidence["schema_version"] != 1:
        raise ValueError("Unsupported allergen evidence version")
    known = {food: frozenset(groups) for food, groups in evidence["positive_name_evidence"].items()}
    unknown = frozenset(evidence["unverified_product_labels"])
    return known, unknown

"""Conservative ingredient-exclusion relationships, independent of availability matching."""

# Named composition, or a plausible named source that warrants precautionary exclusion.
# These edges say nothing about the ingredients of another product or cross-contact.
EXCLUSION_LINKS = {
    "milk": frozenset({"whole_milk", "cream", "淡奶油", "butter", "unsalted_butter",
                       "cheese", "parmesan", "mozzarella", "cheddar", "yogurt", "plain_yogurt", "paneer"}),
    "fish": frozenset({"fish_sauce", "fish_stock"}),
    "sesame": frozenset({"sesame_oil", "white_sesame_seed"}),
}

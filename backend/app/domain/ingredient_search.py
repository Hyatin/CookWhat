"""Resolve a user's text against the active database vocabulary."""
import json
import unicodedata
from collections import defaultdict
from difflib import get_close_matches
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session, selectinload

from backend.app.domain.localization import resolve_name
from backend.app.domain.models import Ingredient

ALIASES = Path(__file__).resolve().parents[3] / "data/mappings/ingredient_aliases.json"


# English primary names shared by two catalog states.
ENGLISH_STATE_NAMES = {"rice": "Cooked rice", "uncooked_rice": "Uncooked rice"}


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


class IngredientCatalog:
    def __init__(self, session: Session):
        aliases = json.loads(ALIASES.read_text())
        compatibility = {}
        if inspect(session.connection()).has_table("ingredient_canonical_compatibility"):
            compatibility = dict(session.execute(text(
                "SELECT legacy_id, canonical_id FROM ingredient_canonical_compatibility"
            )).tuples().all())
        self.compatibility = compatibility
        self.names = {}
        self.terms = defaultdict(set)
        for item in session.query(Ingredient).options(selectinload(Ingredient.names)):
            if item.id.startswith("_unresolved:"):
                continue
            self.names[item.id] = {locale: resolve_name(item.names, locale, item.id)
                                   for locale in ("zh-CN", "en")}
            if item.id in ENGLISH_STATE_NAMES:
                self.names[item.id]["en"] = ENGLISH_STATE_NAMES[item.id]
                self.terms[normalized(ENGLISH_STATE_NAMES[item.id])].add(item.id)
            canonical = compatibility.get(item.id, item.id)
            self.terms[normalized(item.id)].add(canonical)
            for name in item.names:
                self.terms[normalized(name.name)].add(canonical)
            for alias in aliases.get(item.id, []):
                self.terms[normalized(alias)].add(canonical)

        if inspect(session.connection()).has_table("phase_ii_ingredient_alias"):
            for label, identifier in session.execute(text("SELECT label,ingredient_id FROM phase_ii_ingredient_alias")):
                self.terms[normalized(label)].add(identifier)

    def label(self, identifier, locale):
        return self.names.get(identifier, {}).get(locale, identifier)

    def search(self, query: str, locale: str, limit: int = 12):
        text = query.strip()
        key = normalized(text)
        exact = self.terms.get(key, set())
        ordered = sorted(exact)
        if key and not exact:
            terms = sorted((t for t in self.terms if key in t),
                           key=lambda t: (not t.startswith(key), len(t), t))
            if not terms:
                terms = get_close_matches(key, self.terms, n=5, cutoff=0.7)
            for term in terms:
                ordered.extend(i for i in sorted(self.terms[term]) if i not in ordered)
                if len(ordered) >= limit:
                    break
        if not key:
            ordered = sorted(self.names.keys() - self.compatibility.keys())
        status = "exact" if len(exact) == 1 else "ambiguous" if exact else "suggestions" if ordered else "unknown"
        return {"status": status, "items": [
            {"id": i, "name": self.label(i, locale)} for i in ordered[:limit]
        ]}

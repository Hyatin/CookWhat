"""Resolve a user's text against the active database vocabulary."""
import json
import unicodedata
from collections import defaultdict
from difflib import get_close_matches
from pathlib import Path

from sqlalchemy.orm import Session, selectinload

from backend.app.domain.localization import resolve_name
from backend.app.domain.models import Ingredient

ALIASES = Path(__file__).resolve().parents[3] / "data/mappings/ingredient_aliases.json"


def normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().casefold()


class IngredientCatalog:
    def __init__(self, session: Session):
        aliases = json.loads(ALIASES.read_text())
        self.names = {}
        self.primary = defaultdict(set)
        self.aliases = defaultdict(set)
        self.terms = defaultdict(set)
        for item in session.query(Ingredient).options(selectinload(Ingredient.names)):
            if item.id.startswith("_unresolved:"):
                continue
            self.names[item.id] = {locale: resolve_name(item.names, locale, item.id)
                                   for locale in ("zh-CN", "en")}
            self.terms[normalized(item.id)].add(item.id)
            for name in item.names:
                if name.is_primary:
                    self.primary[name.locale, name.name].add(item.id)
                else:
                    self.aliases[name.name].add(item.id)
                self.terms[normalized(name.name)].add(item.id)
            for alias in aliases.get(item.id, []):
                self.aliases[alias].add(item.id)
                self.terms[normalized(alias)].add(item.id)

    def label(self, identifier, locale):
        return self.names.get(identifier, {}).get(locale, identifier)

    def search(self, query: str, locale: str, limit: int = 12):
        text = query.strip()
        key = normalized(text)
        exact = ({text} if text in self.names else
                 self.primary.get((locale, text)) or self.aliases.get(text) or self.terms.get(key, set()))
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
            ordered = sorted(self.names)
        status = "exact" if len(exact) == 1 else "ambiguous" if exact else "suggestions" if ordered else "unknown"
        return {"status": status, "items": [
            {"id": i, "name": self.label(i, locale)} for i in ordered[:limit]
        ]}

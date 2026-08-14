"""Shared localization helper for all entities with localized names."""

from backend.app.domain.enums import DEFAULT_LOCALE


def resolve_name(
    names: list,
    locale: str,
    entity_id: str,
) -> str:
    """Resolve display name from a list of localized name objects.

    Each name object must have attributes: locale, name, is_primary.

    Fallback order:
        1. requested locale + is_primary
        2. DEFAULT_LOCALE (zh-CN) + is_primary
        3. any is_primary
        4. entity_id (canonical ID)
    """
    # 1. Exact locale primary
    for n in names:
        if n.locale == locale and n.is_primary:
            return n.name

    # 2. Default locale primary
    if locale != DEFAULT_LOCALE:
        for n in names:
            if n.locale == DEFAULT_LOCALE and n.is_primary:
                return n.name

    # 3. Any primary
    for n in names:
        if n.is_primary:
            return n.name

    # 4. Canonical ID
    return entity_id

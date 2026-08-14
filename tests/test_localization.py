"""S3: Localization fallback tests."""
from types import SimpleNamespace

from backend.app.domain.localization import resolve_name


def _make_names(spec: list[tuple[str, str, bool]]) -> list[SimpleNamespace]:
    """Helper: [(locale, name, is_primary), ...]"""
    return [SimpleNamespace(locale=l, name=n, is_primary=p) for l, n, p in spec]


def test_exact_locale_match():
    names = _make_names([
        ("zh-CN", "番茄", True),
        ("en", "Tomato", True),
    ])
    assert resolve_name(names, "en", "tomato") == "Tomato"


def test_zh_cn_fallback_when_locale_missing():
    names = _make_names([
        ("zh-CN", "番茄", True),
        ("en", "Tomato", True),
    ])
    assert resolve_name(names, "nl", "tomato") == "番茄"


def test_any_primary_fallback():
    names = _make_names([
        ("en", "Tomato", True),
    ])
    # Request zh-CN, not present; fallback to en primary
    assert resolve_name(names, "zh-CN", "tomato") == "Tomato"


def test_entity_id_fallback():
    names = _make_names([])
    assert resolve_name(names, "zh-CN", "tomato") == "tomato"


def test_non_primary_ignored():
    """Non-primary names should not be selected by fallback."""
    names = _make_names([
        ("zh-CN", "西红柿", False),  # alias, not primary
        ("zh-CN", "番茄", True),
    ])
    assert resolve_name(names, "zh-CN", "tomato") == "番茄"


def test_zh_cn_primary_chosen_over_non_primary_en():
    names = _make_names([
        ("en", "Tomato", False),       # alias
        ("zh-CN", "番茄", True),
    ])
    assert resolve_name(names, "nl", "tomato") == "番茄"


def test_en_locale():
    names = _make_names([
        ("zh-CN", "番茄", True),
        ("en", "Tomato", True),
    ])
    assert resolve_name(names, "en", "tomato") == "Tomato"


def test_single_zh_cn_primary():
    names = _make_names([
        ("zh-CN", "番茄", True),
    ])
    assert resolve_name(names, "zh-CN", "tomato") == "番茄"
    # Even requesting en falls back to zh-CN
    assert resolve_name(names, "en", "tomato") == "番茄"

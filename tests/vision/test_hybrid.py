from backend.app.vision.hybrid import Evidence, fuse, gtin, packaging_candidates
from backend.app.vision.schemas import BBox, DetectionStatus


def test_fusion_requires_text_for_packaging_and_preserves_conflict():
    box = BBox(0, 0, .8, .8)
    modes = {"milk": "text", "egg": "visual"}
    proposed = [Evidence("milk", "siglip", .95, box)]
    assert fuse(proposed, modes)[0].status == DetectionStatus.UNKNOWN
    proposed += [Evidence("milk", "barcode", 1, box), Evidence("egg", "siglip", .5, box)]
    result, = fuse(proposed, modes)
    assert result.status == DetectionStatus.AMBIGUOUS
    assert [item.ingredient_id for item in result.candidates] == ["milk", "egg"]


def test_gtin_and_packaging_alias_normalization():
    assert gtin("5449000000996") == "05449000000996"
    assert gtin("5449000000990") is None
    assert gtin("544900000099６") is None
    assert packaging_candidates("COCA-COLA ORIGINAL", {"coca cola original": "可口可乐"}) == ["可口可乐"]

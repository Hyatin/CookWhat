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


def test_private_candidate_routes_ambiguous_visual_identity_to_parent():
    from PIL import Image

    from backend.app.vision.providers.hybrid_candidate import HybridCandidate

    route = {"aged_cheese": {"visual_exact_allowed": False, "visual_ancestor": "cheese"}}
    candidate = HybridCandidate(
        {"aged_cheese": "direct", "cheese": "direct"}, corroboration_routes=route,
        crop_classifier=lambda _: [{"id": "aged_cheese", "tier": "high"}],
        ocr_reader=lambda _: "Aged Cheese",
        packaging_aliases={"aged cheese": "aged_cheese"},
    )
    with Image.new("RGB", (128, 128)) as image:
        result = candidate.recognize_image(image)
    assert [(row.candidates[0].ingredient_id, row.candidates[0].source_label) for row in result.detections] == [
        ("cheese", "siglip"), ("aged_cheese", "ocr"),
    ]

"""Preserve the frozen encoder's horizontal-first 8-bit bicubic resize."""

from PIL import Image


def encoder_resize(image: Image.Image) -> Image.Image:
    # Pillow 13 may reverse the passes for tall images. Intermediate 8-bit
    # rounding makes the two orders observably different.
    with image.resize((224, image.height), Image.Resampling.BICUBIC) as horizontal:
        return horizontal.resize((224, 224), Image.Resampling.BICUBIC)

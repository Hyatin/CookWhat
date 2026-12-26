"""Generate only synthetic gradients. Compare two installations of the same Worker."""

import hashlib
import sys
from pathlib import Path

from PIL import Image, features

from backend.app.vision.jobs import prepare_photo


def main(folder, generate):
    print(
        Image.__version__,
        features.version("jpg"),
        features.version("webp"),
        file=sys.stderr,
    )
    for fmt in ("JPEG", "WEBP", "PNG"):
        for size in [(85, 67), (1711, 1133)]:
            for orientation in (1, 6, 8):
                path = folder / f"{fmt}-{size[0]}-{orientation}"
                if generate:
                    im = Image.linear_gradient("L").resize(size).convert("RGB")
                    im.paste((50, 132, 27), (2, 3, 44, 55))
                    ex = Image.Exif()
                    ex[274] = orientation
                    with path.open("xb") as f:
                        im.save(f, format=fmt, exif=ex)
                with prepare_photo(path.read_bytes()) as out:
                    print(
                        path.name,
                        out.size,
                        out.mode,
                        hashlib.sha256(out.tobytes()).hexdigest(),
                    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:] == ["--generate"])

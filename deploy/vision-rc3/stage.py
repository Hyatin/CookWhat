"""Stage pinned Worker Python sources, sharing the immutable model read-only."""

import hashlib
import shutil
import sys
from pathlib import Path

source, target = map(Path, sys.argv[1:])
target.mkdir()
shutil.copytree(
    source / "backend", target / "backend", ignore=shutil.ignore_patterns("__pycache__")
)
provider = target / "backend/app/vision/providers/siglip2.py"
text = provider.read_text()
old = "image.resize((224, 224), Image.Resampling.BICUBIC)"
if (
    text.count(old) != 1
    or hashlib.sha256(provider.read_bytes()).hexdigest()
    != "61d1b6db50b5abe7dca8f292689e927a910ed54293a780b399f28357fbba083d"
):
    raise SystemExit("Unexpected frozen encoder")
provider.write_text(
    text.replace(
        "from PIL import Image", "from .preprocessing import encoder_resize"
    ).replace(old, "encoder_resize(image)")
)
shutil.copyfile(
    Path(__file__).with_name("preprocessing.py"), provider.with_name("preprocessing.py")
)
(target / "model").symlink_to(source.resolve() / "model", target_is_directory=True)

# The Worker has no telemetry collector. Match Web's explicit local-only setup.
jobs = target / "backend/app/vision/jobs.py"
if (
    hashlib.sha256(jobs.read_bytes()).hexdigest()
    != "fa1e9f51b89ba1cb1070e5e478ead528ca358d4bc08c2cf729a720d09175ffa2"
):
    raise SystemExit("Unexpected frozen Worker entrypoint")
jobs.write_text(
    jobs.read_text().replace(
        "FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)",
        "FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, "
        'telemetry={"tracing": False, "metrics": False, "logs": False})',
    )
)

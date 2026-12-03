"""Bounded photo processing with a lazily loaded, reusable vision provider."""
import asyncio
import importlib.util
import io
import tempfile
from pathlib import Path

from fastapi import HTTPException, Request

ROOT = Path(__file__).resolve().parents[3]
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
TIMEOUT = 60


def ready(enabled: bool) -> bool:
    if not enabled or not all(importlib.util.find_spec(m) for m in ("PIL", "torch", "transformers")):
        return False
    from huggingface_hub.constants import HF_HUB_CACHE
    snapshot = Path(HF_HUB_CACHE) / "models--google--owlvit-base-patch32/snapshots/cbc355fb364588351c5d51c7f74465e8e7ec6f72"
    return all((snapshot / f).is_file() for f in (
        "model.safetensors", "preprocessor_config.json", "config.json",
        "vocab.json", "merges.txt", "tokenizer_config.json",
    ))


async def read_limited(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None:
        if not declared.isdecimal():
            raise HTTPException(400, "invalid_length")
        if int(declared) > limit:
            raise HTTPException(413, "body_too_large")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "body_too_large")
        data.extend(chunk)
    return bytes(data)


def sanitize(data: bytes, dest: Path):
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > MAX_PIXELS:
                raise HTTPException(413, "too_many_pixels")
            img.load()
            normalized = ImageOps.exif_transpose(img).convert("RGB")
            normalized.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            normalized.save(dest, format="JPEG", quality=92, exif=b"")
    except Image.DecompressionBombError:
        raise HTTPException(413, "too_many_pixels") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise HTTPException(415, "invalid_image") from None


def owlvit_service():
    from backend.app.vision.providers.owlvit import OwlViTRecognizer
    from backend.app.vision.service import VisionService
    from backend.app.vision.vocabulary import VisionVocabulary

    root = ROOT / "data/vision"
    vocabulary = VisionVocabulary(root / "vocabulary.json", root / "label_mappings.json")
    return VisionService(OwlViTRecognizer(vocabulary), vocabulary)


class PhotoRunner:
    def __init__(self, factory):
        self.factory = factory
        self.service = None
        self.pending = None

    @property
    def busy(self):
        return self.pending is not None and not self.pending.done()

    def _infer(self, data):
        with tempfile.TemporaryDirectory(prefix="cookwhat-photo-") as directory:
            photo = Path(directory) / "input.jpg"
            sanitize(data, photo)
            if self.service is None:
                self.service = self.factory()
            return self.service.recognize(photo)

    async def recognize(self, data):
        if self.busy:
            raise HTTPException(429, "vision_busy")
        self.pending = asyncio.create_task(asyncio.to_thread(self._infer, data))
        self.pending.add_done_callback(lambda task: None if task.cancelled() else task.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(self.pending), TIMEOUT)
        except TimeoutError:
            raise HTTPException(504, "vision_timeout") from None
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "vision_failed") from None


def yolo_ready(model):
    path = Path(model)
    return (path.is_file() and path.with_suffix(".json").is_file()
            and all(importlib.util.find_spec(m) for m in ("onnxruntime", "PIL", "numpy")))


def yolo_world_service(model):
    from backend.app.vision.providers.yolo_world import YoloWorldRecognizer
    from backend.app.vision.service import VisionService

    recognizer = YoloWorldRecognizer(Path(model), ROOT / "data/vision/open_vocab/prompts-v1.json",
                                     threads=4, threshold=.35)
    return VisionService(recognizer, None)

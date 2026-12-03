"""One bounded offline recognizer subprocess per photo on the Pi."""
import asyncio
import importlib.util
import io
import json
import os
import sys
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


async def recognize(data: bytes):
    with tempfile.TemporaryDirectory(prefix="cookwhat-photo-") as directory:
        photo = Path(directory) / "input.jpg"
        await asyncio.to_thread(sanitize, data, photo)
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(ROOT / "scripts/recognize_ingredients.py"), str(photo), "--json",
            cwd=ROOT, env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                           "HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false"},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=TIMEOUT)
        except TimeoutError:
            raise HTTPException(504, "vision_timeout") from None
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode:
            raise HTTPException(503, "vision_failed")
        return json.loads(stdout)

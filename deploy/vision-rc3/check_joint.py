"""Loopback smoke of the real Worker through Web; uploads an authorized local test image."""

import sys
import time
from pathlib import Path

import httpx

base, image_path = sys.argv[1:]
image = Path(image_path).read_bytes()
with httpx.Client(base_url=base, timeout=30, trust_env=False) as client:
    assert client.get("/api/v1/health").raise_for_status().json()["status"] == "ok"
    status = client.get("/api/v1/vision/status").raise_for_status().json()
    assert status["available"]
    assert len(status["supported_ingredients"]) == 52
    assert len(status["experimental_ingredients"]) == 185
    start = time.monotonic()
    job = (
        client.post(
            "/api/v1/vision/jobs?experimental=1",
            content=image,
            headers={
                "X-Photo-Sizes": str(len(image)),
                "Content-Type": "application/octet-stream",
            },
        )
        .raise_for_status()
        .json()
    )
    while time.monotonic() - start < 90:
        result = (
            client.get(f"/api/v1/vision/jobs/{job['id']}").raise_for_status().json()
        )
        if result["status"] in {"complete", "cancelled", "timeout"}:
            break
        time.sleep(0.35)
    assert result["status"] == "complete", result["status"]
    assert any(item["id"] == "egg" for item in result["photos"][0]["candidates"])
    assert (
        client.post(
            "/api/v1/recommendations",
            json={"user_ingredients": ["egg", "tomato"], "limit": 1},
        )
        .raise_for_status()
        .json()["can_cook_now"]
    )
    print(
        f"PASS health, 237-class status, upload, egg result and recipe recommendation ({time.monotonic() - start:.2f} s)"
    )

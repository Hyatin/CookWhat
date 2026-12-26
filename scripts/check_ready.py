"""Cross-check a frozen-catalog recommendation against independent SQLite requirements."""

import asyncio
import sqlite3
import sys
from pathlib import Path
from statistics import median
from time import monotonic
from resource import getrusage, RUSAGE_SELF

import httpx
from backend.app.web.app import create_app


async def run(database: Path):
    app = create_app(database)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client,
    ):
        samples = []
        path = "/api/v1/recommendations"
        query = {"user_ingredients": ["egg", "tomato"], "limit": 24}
        for _ in range(7):
            start = monotonic()
            response = await client.post(path, json=query)
            response.raise_for_status()
            samples.append(round((monotonic() - start) * 1000))
        data = response.json()
        print(
            data["totals"],
            "warm median ms",
            median(samples[1:]),
            "RSS KiB",
            getrusage(RUSAGE_SELF).ru_maxrss,
        )
        db = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        allowed = {"tomato", "egg", "water"}
        profile = {
            row[0]
            for row in db.execute(
                "SELECT ingredient_id FROM seasoning_profiles WHERE availability='BASIC'"
            )
        }
        seen = set()
        total = data["totals"]["can_cook_now"]
        for offset in range(0, total, 24):
            if offset:
                data = (
                    (await client.post(path, json={**query, "offset": offset}))
                    .raise_for_status()
                    .json()
                )
            for card in data["can_cook_now"]:
                assert not card["missing"] and all(
                    g["satisfied"] for g in card["equipment_groups"]
                )
                assert card["dish_id"] not in seen
                seen.add(card["dish_id"])
                swaps = {
                    s["required"]["id"]
                    for s in card["substitutions"]
                    if s["available"]["id"] in allowed | profile
                }
                required = {
                    r[0]
                    for r in db.execute(
                        "SELECT ingredient_id FROM recipe_ingredients WHERE recipe_id=? AND role IN ('CORE','REQUIRED','SEASONING')",
                        (card["recipe_id"],),
                    )
                }
                assert required and required <= allowed | profile | swaps, (
                    card["recipe_id"],
                    required - allowed - profile - swaps,
                )
        assert len(seen) == total > 0
        db.close()


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))

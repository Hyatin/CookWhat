"""Verify CookWhat recommendations on an actual catalog using editorial acceptance cases."""
import argparse
import asyncio
import json
import subprocess
import sys
import os
from pathlib import Path
from statistics import median
from time import perf_counter

import httpx

from backend.app.domain.schemas import RecommendationRequest
from backend.app.web.app import create_app

# Expected dishes were chosen from the catalog by household use, not old rank.
CASES = (
    (("potato", "beef"), {10, 390}),
    (("potato", "tomato", "beef"), {169}),
    (("tomato", "beef"), {388, 169}),
    (("tomato", "pork"), {2261}),
    (("tomato", "egg"), {1, 526, 530}),
    (("potato", "pork"), {367, 116, 822}),
    (("potato", "chicken"), {1271, 828}),
    (("potato", "carrot"), {691, 1004}),
    (("pork", "cabbage"), {150, 353, 825}),
    (("pork", "onion"), {349, 1199}),
    (("pork", "tofu"), {3, 1476, 1880, 1716}),
    (("beef", "onion"), {373, 1753}),
    (("beef", "carrot"), {374, 817}),
    (("chicken", "carrot"), {331, 1225, 554}),
    (("chicken", "onion"), {344, 307}),
    (("chicken", "rice"), {1338, 2194}),
    (("egg", "rice"), {7, 1817}),
    (("egg", "noodles"), {1344, 1433, 1434}),
    (("tomato", "noodles"), {1433, 969}),
    (("cabbage", "tofu"), {430}),
    (("tomato", "tofu"), {446, 541, 1467, 961}),
    (("chicken", "cabbage"), {312, 558}),
    (("beef_brisket", "potato"), {10}),
    (("pork_belly", "cabbage"), {150, 251}),
)
TOOLS = ["wok", "frying_pan", "pot", "saucepan"]
GROUPS = ("can_cook_now", "add_few_ingredients")


async def verify(database, endpoint):
    app = create_app(database)
    timings = []
    results = {}
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        base_url=endpoint, trust_env=False,
    ) as client:
        for index, (foods, expected) in enumerate(CASES):
            locale = ("zh-CN", "en")[index % 2]
            payload = dict(user_ingredients=list(foods), user_equipment=TOOLS, locale=locale)
            start = perf_counter()
            response = await client.post("/api/v1/recommendations", json=payload)
            timings.append((perf_counter() - start) * 1000)
            response.raise_for_status()
            groups = response.json()
            top = {group: groups[group][:10] for group in GROUPS}
            engine_result = app.state.recommendations.recommend(RecommendationRequest(**payload),
                                                                 include_unavailable=False)
            relevance = {d.selected_variant.recipe_id: d.selected_variant for g in GROUPS
                         for d in getattr(engine_result, g)}
            for group in GROUPS:
                cards = groups[group]
                assert all(relevance[card["recipe_id"]].primary_matches for card in cards), foods
                matches = [(relevance[card["recipe_id"]].component, -relevance[card["recipe_id"]].primary_matches)
                           for card in cards]
                assert matches == sorted(matches), (foods, group)
            top_ids = {card["recipe_id"] for group in GROUPS for card in top[group]}
            assert expected.intersection(top_ids), (foods, expected, top_ids)
            assert not top_ids.intersection({70, 99, 188, 189, 190, 261}), (foods, top_ids)
            name = "+".join(foods)
            results[name] = {"locale": locale, "matched_expected_ids": sorted(expected & top_ids),
                             "top_10_by_group": top}
        for foods in ([], ["salt", "cooking_oil"]):
            empty = await client.post("/api/v1/recommendations", json={"user_ingredients": foods})
            empty.raise_for_status()
            assert empty.json() == {group: [] for group in GROUPS}
        for foods, expected_id in ((["potato", "beef"], 10), (["potato", "tomato", "beef"], 169),
                                   (["tomato", "beef"], 388)):
            first = results["+".join(foods)]["top_10_by_group"]["add_few_ingredients"][0]
            assert first["recipe_id"] == expected_id, (foods, first)
        target = results["potato+beef"]["top_10_by_group"]["add_few_ingredients"]
        assert 390 in [r["recipe_id"] for r in target[:3]]
        assert target[0]["missing"] and all(r["role"] == "SEASONING" for r in target[0]["missing"])
        no_tools = await client.post("/api/v1/recommendations", json={
            "user_ingredients": ["potato", "beef"], "user_equipment": [],
        })
        no_tools.raise_for_status()
        stew = next(r for r in no_tools.json()["add_few_ingredients"] if r["recipe_id"] == 10)
        assert any(not item["satisfied"] for item in stew["equipment_groups"])
        generic = await client.post("/api/v1/recommendations", json={
            "user_ingredients": ["pork", "tofu"], "user_equipment": TOOLS,
        })
        generic.raise_for_status()
        assert 1880 not in {r["recipe_id"] for r in generic.json()["can_cook_now"]}
        stuffed = next(r for r in generic.json()["add_few_ingredients"] if r["recipe_id"] == 1880)
        assert sum(item["role"] == "CORE" for item in stuffed["missing"]) >= 2
        semaphore = asyncio.Semaphore(4)

        async def sample(index):
            foods, _ = CASES[index]
            async with semaphore:
                start = perf_counter()
                response = await client.post("/api/v1/recommendations", json={
                    "user_ingredients": list(foods), "user_equipment": TOOLS,
                })
                response.raise_for_status()
                return (perf_counter() - start) * 1000

        concurrent = await asyncio.gather(*(sample(i) for i in range(len(CASES))))
    def stats(samples):
        ordered = sorted(samples)
        return {"requests": len(samples), "p50_ms": round(median(ordered), 2),
                "p95_ms": round(ordered[(95 * len(samples) + 99) // 100 - 1], 2)}
    return {"cases": len(CASES), "serial_http": stats(timings), "concurrent_4_http": stats(concurrent),
            "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=19375)
    args = parser.parse_args()
    endpoint = f"http://127.0.0.1:{args.port}"
    env = dict(os.environ, COOKWHAT_RECIPE_DB=str(args.database.resolve()), COOKWHAT_BASE_PATH="",
               COOKWHAT_PUBLIC="")
    for setting in ("COOKWHAT_USER_DB", "COOKWHAT_SITE_KEY", "COOKWHAT_VISION"):
        env.pop(setting, None)
    with args.output.with_suffix(".server.log").open("w") as log:
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.web.app:app",
                                    "--host", "127.0.0.1", "--port", str(args.port), "--no-access-log"],
                                   env=env, stdout=log, stderr=log)
        try:
            from time import sleep
            with httpx.Client(base_url=endpoint, trust_env=False) as client:
                for _ in range(60):
                    try:
                        if client.get("/api/v1/health").is_success:
                            break
                    except httpx.TransportError:
                        pass
                    if process.poll() is not None:
                        raise RuntimeError("Candidate server exited. See server log.")
                    sleep(0.2)
                else:
                    raise RuntimeError("Candidate health check timed out")
            report = asyncio.run(verify(args.database, endpoint))
        finally:
            process.terminate()
            process.wait(timeout=10)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f'{report["cases"]} cases passed; serial HTTP p95 {report["serial_http"]["p95_ms"]} ms; concurrency 4 p95 {report["concurrent_4_http"]["p95_ms"]} ms')

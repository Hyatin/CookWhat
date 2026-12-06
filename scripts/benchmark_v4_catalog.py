"""Measure recommendation API latency using isolated catalog copies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import resource
import sqlite3
import time

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.recommendation.engine import RecommendationEngine
from backend.app.web.app import create_app

REQUESTS = [
    {"user_ingredients": ["egg", "tomato"], "user_equipment": ["wok"], "locale": "zh-CN"},
    {"user_ingredients": ["rice", "chicken_breast", "broccoli"], "user_equipment": ["pot"], "locale": "en"},
    {"user_ingredients": ["tofu", "garlic", "mushroom"], "user_equipment": ["frying_pan"],
     "seasoning_availability": "WELL_STOCKED", "locale": "en"},
]


def synthetic(source, target, total):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as db:
            src.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            originals = db.execute("SELECT id,dish_id FROM recipe_variants WHERE status='active' ORDER BY id").fetchall()
            children = ["recipe_ingredients", "recipe_equipment"]
            with db:
                for index in range(total - len(originals)):
                    recipe, dish = originals[index % len(originals)]
                    new_dish = f"synthetic-{index}"
                    db.execute("INSERT INTO dishes SELECT ?,cuisine_id FROM dishes WHERE id=?", (new_dish, dish))
                    db.execute("INSERT INTO dish_names(dish_id,locale,name,is_primary) "
                               "SELECT ?,locale,name,is_primary FROM dish_names WHERE dish_id=?", (new_dish, dish))
                    columns = [r[1] for r in db.execute("PRAGMA table_info(recipe_variants)") if r[1] not in {"id", "dish_id"}]
                    columns = ",".join(columns)
                    new_id = db.execute(
                        f"INSERT INTO recipe_variants(dish_id,{columns}) "
                        f"SELECT ?,{columns} FROM recipe_variants WHERE id=?", (new_dish, recipe)
                    ).lastrowid
                    for table in children:
                        cols = ",".join(r[1] for r in db.execute(f"PRAGMA table_info({table})")
                                        if r[1] not in {"id", "recipe_id"})
                        db.execute(f"INSERT INTO {table}(recipe_id,{cols}) "
                                   f"SELECT ?,{cols} FROM {table} WHERE recipe_id=?", (new_id, recipe))
                db.execute("ANALYZE")


def benchmark(database, requests, concurrency, expected=None):
    statements = []
    def query(*args):
        statements.append(args[2])

    with TestClient(create_app(database)) as client:
        warm = [client.post("/api/v1/recommendations", json=body) for body in REQUESTS]
        for response in warm:
            response.raise_for_status()
        hashes = [hashlib.sha256(response.content).hexdigest() for response in warm]
        if expected is not None and hashes != expected:
            raise RuntimeError("Recommendation response differs from the baseline")
        event.listen(Engine, "before_cursor_execute", query)
        before = time.process_time()
        wall = time.perf_counter()
        def send(i):
            start = time.perf_counter()
            response = client.post("/api/v1/recommendations", json=REQUESTS[i % len(REQUESTS)])
            return (time.perf_counter() - start) * 1000, response.is_success and (
                hashlib.sha256(response.content).hexdigest() == hashes[i % len(REQUESTS)]
            )
        try:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                results = list(pool.map(send, range(requests)))
        finally:
            event.remove(Engine, "before_cursor_execute", query)
        samples = sorted(sample for sample, _ in results)
        return {
            "requests": requests, "concurrency": concurrency,
            **{f"p{q}_ms": round(samples[math.ceil(q / 100 * requests) - 1], 2) for q in (50, 95, 99)},
            "errors_or_mismatches": sum(not ok for _, ok in results),
            "cpu_percent_of_one_core": round(100 * (time.process_time() - before) / (time.perf_counter() - wall), 1),
            "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "sql_statements": len(statements), "response_sha256": hashes,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline-engine", type=Path)
    parser.add_argument("--requests", type=int, default=24)
    parser.add_argument("--scales", type=int, nargs="*", default=[5000, 10000])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report = {}

    def record(name, database, expected=None):
        report[name] = []
        for concurrency in (1, 4):
            result = benchmark(database, args.requests, concurrency, expected)
            report[name].append(result)
            temporary = args.output / "report.tmp"
            temporary.write_text(json.dumps(report, indent=2) + "\n")
            temporary.replace(args.output / "report.json")

    if args.baseline_engine:
        spec = importlib.util.spec_from_file_location("baseline", args.baseline_engine)
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
        class Uncached:
            def __init__(self, session):
                self.bind = session.get_bind()

            def recommend(self, request, **kwargs):
                with Session(self.bind) as session:
                    return baseline.RecommendationEngine(session).recommend(request)

        original = RecommendationEngine.__dict__["from_readonly_catalog"]
        RecommendationEngine.from_readonly_catalog = classmethod(lambda cls, session: Uncached(session))
        try:
            record("baseline", args.database)
        finally:
            RecommendationEngine.from_readonly_catalog = original
    expected = report["baseline"][0]["response_sha256"] if "baseline" in report else None
    record("candidate", args.database, expected)
    for size in args.scales:
        target = args.output / f"synthetic-{size}.sqlite"
        synthetic(args.database, target, size)
        record(str(size), target)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

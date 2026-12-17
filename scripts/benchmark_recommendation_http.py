"""Measure serial and concurrent recommendations over loopback HTTP."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx

from scripts.benchmark_v4_catalog import synthetic
from scripts.verify_home_recommendations import CASES, TOOLS


def run(database, port, log, requests):
    url = f"http://127.0.0.1:{port}"
    env = dict(os.environ, COOKWHAT_RECIPE_DB=str(database.resolve()), COOKWHAT_BASE_PATH="",
               COOKWHAT_PUBLIC="", COOKWHAT_VISION="")
    for key in ("COOKWHAT_USER_DB", "COOKWHAT_SITE_KEY"):
        env.pop(key, None)
    with log.open("w") as stream, subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.web.app:app",
         "--port", str(port), "--no-access-log"], env=env, stdout=stream, stderr=stream,
    ) as server, httpx.Client(base_url=url, trust_env=False, timeout=30) as client:
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError(f"Server failed. See {log}")
                try:
                    client.get("/api/v1/health").raise_for_status()
                    break
                except httpx.TransportError:
                    time.sleep(0.2)
            else:
                raise RuntimeError(f"Server health timed out. See {log}")

            def recommend(i):
                start = time.perf_counter()
                foods, _ = CASES[i % len(CASES)]
                try:
                    result = client.post("/api/v1/recommendations",
                                         json={"user_ingredients": foods, "user_equipment": TOOLS, "locale": "en"})
                    result.raise_for_status()
                    groups = {k: [r["recipe_id"] for r in v[:10]] for k, v in result.json().items()}
                    return (time.perf_counter() - start) * 1000, groups
                except httpx.HTTPError:
                    return (time.perf_counter() - start) * 1000, None

            def cpu_seconds():
                stat = Path(f"/proc/{server.pid}/stat").read_text().rsplit(")", 1)[1].split()
                return (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")

            reports = {}
            reference = []
            for concurrency in (1, 4):
                wall, cpu = time.perf_counter(), cpu_seconds()
                with ThreadPoolExecutor(concurrency) as pool:
                    samples = list(pool.map(recommend, range(requests)))
                latencies = sorted(t for t, _ in samples)
                rss = next(line for line in Path(f"/proc/{server.pid}/status").read_text().splitlines()
                           if line.startswith("VmHWM:")).split()[1]
                groups = [g for _, g in samples]
                reports[concurrency] = {
                    **{f"p{q}_ms": round(latencies[math.ceil(q / 100 * requests) - 1], 2) for q in (50, 95, 99)},
                    "requests": requests, "errors": groups.count(None),
                    "order_disagreements": sum(g != r for g, r in zip(groups, reference)),
                    "cpu_percent_of_one_core": round(100 * (cpu_seconds() - cpu) / (time.perf_counter() - wall), 1),
                    "peak_rss_kib": int(rss),
                }
                reference = groups
            return {"performance": reports, "top_10": reference}
        finally:
            server.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scales", type=int, nargs="*", default=[5000, 10000])
    parser.add_argument("--port", type=int, default=19376)
    parser.add_argument("--requests", type=int, default=len(CASES))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for size in ["actual", *args.scales]:
        database = args.database
        if size != "actual":
            database = args.output / f"synthetic-{size}.sqlite"
            if not database.exists():
                temporary = database.with_suffix(".building")
                temporary.unlink(missing_ok=True)
                synthetic(args.database, temporary, size)
                temporary.replace(database)
        report = run(database, args.port, args.output / f"{size}.log", args.requests)
        (args.output / f"{size}.json").write_text(json.dumps(report, indent=2) + "\n")
        print(size, report["performance"], flush=True)


if __name__ == "__main__":
    main()

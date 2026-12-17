"""Measure asynchronous acceptance, queue and business latency on a local Pi instance."""
import argparse
import asyncio
import json
import math
import os
import subprocess
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.parse import urlparse

import httpx

API = "/api/v1/"


def summary(values):
    if not values:
        return {}
    values = sorted(values)
    return dict(p50=round(median(values), 2), p95=round(values[math.ceil(.95 * len(values)) - 1], 2),
                max=round(values[-1], 2))


async def submit(url, payload, ready, photos=1):
    async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=30) as client:
        capabilities = await client.get(API + "vision/status")
        assert capabilities.json()["available"]
        await ready.wait()
        start = perf_counter()
        reply = await client.post(API + "vision/jobs", content=payload * photos,
                                  headers={"Content-Type": "application/octet-stream",
                                           "X-Photo-Sizes": ",".join([str(len(payload))] * photos)})
        accepted = (perf_counter() - start) * 1000
        if reply.status_code != 202:
            return dict(code=reply.status_code, accepted=accepted)
        job = reply.json()
        async with asyncio.timeout(90):
            while job["status"] not in {"complete", "timeout", "cancelled"}:
                await asyncio.sleep(.2)
                reply = await client.get(API + "vision/jobs/" + job["id"])
                reply.raise_for_status()
                job = reply.json()
        assert job["status"] == "complete", job
        return dict(code=202, accepted=accepted, end_to_end=(perf_counter() - start) * 1000, photos=job["photos"])


async def recommendations(url, stop):
    timings = []
    async with httpx.AsyncClient(base_url=url, timeout=15, trust_env=False) as client:
        while not stop.is_set() or len(timings) < 20:
            start = perf_counter()
            reply = await client.post(API + "recommendations", json={"user_ingredients": ["egg", "tomato"], "locale": "en"})
            reply.raise_for_status()
            timings.append((perf_counter() - start) * 1000)
            await asyncio.sleep(.12)
    return timings


def cpu_time(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


async def monitor(pid, stop):
    samples = []
    start_cpu = cpu_time(pid)
    start = perf_counter()
    while not stop.is_set():
        proc = Path(f"/proc/{pid}/status").read_text().splitlines()
        rss = int(next(line.split()[1] for line in proc if line.startswith("VmRSS:")))
        temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        samples.append(dict(rss_mib=rss / 1024, temp_c=temp))
        await asyncio.sleep(.25)
    command = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, check=False)
    return dict(cpu_mean_pct=round(100 * (cpu_time(pid) - start_cpu) / (perf_counter() - start), 1),
                peak_rss_mib=round(max(s["rss_mib"] for s in samples), 1),
                peak_temp_c=max(s["temp_c"] for s in samples),
                throttle=command.stdout.strip() or command.stderr.strip())


async def main(args):
    payload = args.photo.read_bytes()
    stop = asyncio.Event()
    stop.set()
    baseline = await recommendations(args.url, stop)
    results = []
    for count in args.concurrency:
        stop, ready = asyncio.Event(), asyncio.Event()
        measurements = asyncio.create_task(monitor(args.worker_pid, stop))
        recipes = asyncio.create_task(recommendations(args.url, stop))
        clients = [asyncio.create_task(submit(args.url, payload, ready, args.photos)) for _ in range(count)]
        await asyncio.sleep(.25)
        start = perf_counter()
        ready.set()
        try:
            rows = await asyncio.gather(*clients)
        finally:
            stop.set()
        elapsed = perf_counter() - start
        accepted = [row for row in rows if row["code"] == 202]
        photos = [photo for row in accepted for photo in row["photos"]]
        result = dict(concurrency=count, accepted_codes=dict(Counter(row["code"] for row in rows)),
                      acceptance_ms=summary([row["accepted"] for row in accepted]),
                      e2e_ms=summary([row["end_to_end"] for row in accepted]),
                      stage_ms={key: summary([photo["timing_ms"][key] for photo in photos if key in photo["timing_ms"]])
                                for key in ("queue", "preprocessing", "inference", "processing")},
                      recommendation_ms=summary(await recipes), resources=await measurements,
                      throughput_photos_per_second=round(len(photos) / elapsed, 2))
        print(json.dumps(result), flush=True)
        results.append(result)
    args.output.write_text(json.dumps(dict(baseline_recommendation_ms=summary(baseline), results=results), indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--photo", type=Path, required=True)
    parser.add_argument("--worker-pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--photos", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 2, 4, 8, 12])
    options = parser.parse_args()
    if urlparse(options.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
        parser.error("Use a local acceptance service")
    asyncio.run(main(options))

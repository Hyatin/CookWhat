"""Measure upload, queue, model and candidate output over the private Beta socket."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import time

import httpx
from PIL import Image, ImageOps

from scripts.score_vision100_detector_experiment import score_scene


def run(socket, roster, output):
    with roster.open() as stream:
        reference = {r["id"]:r for r in map(json.loads,stream)}
    holdout = sorted(reference.values(),key=lambda r:r["id"])
    journal=output.with_suffix(".jsonl")
    results=[json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []
    done={row["id"] for row in results}
    durations=[row["seconds"] for row in results]
    owner = {"X-Vision-Owner":"a"*64}
    with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket)), base_url="http://localhost", timeout=15) as client:
        status = client.get("/status").raise_for_status().json()
        for row in holdout:
            if row["id"] in done:
                continue
            data=(roster.parent/row["path"]).read_bytes()
            if hashlib.sha256(data).hexdigest()!=row["sha256"]:
                raise ValueError(f"{row['id']}: holdout hash mismatch")
            start=time.monotonic()
            def send(payload):
                job=client.post("/jobs",headers={**owner,"X-Photo-Sizes":str(len(payload))},content=payload).raise_for_status().json()
                while job["status"] not in {"complete","cancelled","timeout"}:
                    if time.monotonic()-start>35:
                        raise TimeoutError(job["id"])
                    time.sleep(.15)
                    job=client.get("/jobs/"+job["id"],headers=owner).raise_for_status().json()
                assert client.get("/jobs/"+job["id"],headers={"X-Vision-Owner":"b"*64}).status_code==404
                return job

            rejection=None
            try:
                job=send(data)
            except httpx.HTTPStatusError as error:
                if error.response.status_code!=413:
                    raise
                rejection="size_limit"
            else:
                if job["photos"] and job["photos"][0].get("error")=="invalid_image":
                    rejection="invalid_image"
            upload_form="original"
            if rejection:
                with Image.open(BytesIO(data)) as original:
                    image=ImageOps.exif_transpose(original).convert("RGB")
                    image.thumbnail((1024,1024),Image.Resampling.LANCZOS)
                normalized=BytesIO()
                image.save(normalized,format="PNG")
                job=send(normalized.getvalue())
                upload_form="static_derivative_after_"+rejection
            elapsed=time.monotonic()-start
            durations.append(elapsed)
            if job["status"]!="complete" or len(job["photos"])!=1 or job["photos"][0].get("error"):
                raise RuntimeError(f"{row['id']}: {job}")
            hits=job["photos"][0]["candidates"]
            assert all(h.get("tier")=="review" for h in hits), "Candidate bypasses review"
            result={"id":row["id"],"seconds":elapsed,"upload_form":upload_form,
                    "detections":[{"name":h["id"]} for h in hits]}
            results.append(result)
            with journal.open("a") as stream:
                stream.write(json.dumps(result,ensure_ascii=False)+"\n")
    from math import ceil
    from statistics import median
    saved={"per_image":results,"p50":median(durations),"p95":sorted(durations)[ceil(.95*len(durations))-1]}
    output.write_text(json.dumps(saved,ensure_ascii=False,indent=2))
    print(json.dumps({**saved,"per_image":None,"supported_classes":status["supported_classes"],
                      "scenes":score_scene(output,reference,set(status["supported_classes"]))},ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("socket","roster","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    run(args.socket,args.roster,args.output)

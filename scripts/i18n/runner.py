"""Batch runner: concurrency, resume, retries, cache, progress accounting.

Phase-1 policy (spec §3): quality failures are re-translated with the Pro
THINKING configuration, at most 2 extra attempts; records still failing go
to a separate review queue (jobs.status='review'). Retries never consume
extra recipe slots — the manifest fixes the 1000 distinct recipes.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from .config import DEFAULT_MODEL, PROMPT_VERSION, job_id_for
from .mimo_client import MimoClient
from .prepare import WorkItem
from .prompt import build_messages, max_tokens_for, normalize_output
from .quality import checks_passed, run_checks
from .store import JobStore


@dataclass
class JobResult:
    job_id: str
    item: WorkItem
    ok: bool
    output: dict | None
    checks: dict | None
    passed: bool
    tokens_in: int
    tokens_out: int
    reasoning_tokens: int
    cached_tokens: int
    latency_ms: int
    model: str = ""
    reasoning_effort: str | None = None
    error: str | None = None


def _translate_one(client: MimoClient, item: WorkItem, model: str) -> JobResult:
    job_id = job_id_for(item.recipe_id, item.direction, item.source_hash, model)
    messages = build_messages(item.payload, item.source_locale, item.target_locale)
    try:
        raw, usage, latency_ms = client.chat_json(
            messages, max_tokens=max_tokens_for(item.payload)
        )
        output = normalize_output(raw, item.payload, item.source_locale, item.target_locale)
        checks = run_checks(item.payload, output, item.target_locale)
        det = usage.get("completion_tokens_details") or {}
        pdet = usage.get("prompt_tokens_details") or {}
        return JobResult(
            job_id=job_id, item=item, ok=True, output=output,
            checks=checks, passed=checks_passed(checks),
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            reasoning_tokens=int(det.get("reasoning_tokens") or 0),
            cached_tokens=int(pdet.get("cached_tokens") or 0),
            latency_ms=latency_ms, model=model,
            reasoning_effort=client.reasoning_effort,
        )
    except Exception as e:  # noqa: BLE001 — recorded, resumable
        return JobResult(
            job_id=job_id, item=item, ok=False, output=None,
            checks=None, passed=False, tokens_in=0, tokens_out=0,
            reasoning_tokens=0, cached_tokens=0, latency_ms=0,
            model=model, reasoning_effort=client.reasoning_effort,
            error=str(e)[:500],
        )


def run_jobs(
    store: JobStore,
    client: MimoClient,
    items: list[WorkItem],
    model: str = DEFAULT_MODEL,
    workers: int = 3,
    limit: int | None = None,
    progress=None,
    think_client: MimoClient | None = None,
    max_think_retries: int = 2,
    progress_every: int = 0,
) -> dict:
    """Translate work items with resume + cache + quality-retry policy."""
    pending: list[WorkItem] = []
    skipped_cached = 0
    for item in items:
        job_id = job_id_for(item.recipe_id, item.direction, item.source_hash, model)
        if store.is_done(job_id):
            skipped_cached += 1
            continue
        store.upsert_pending(
            job_id, item.recipe_id, item.dish_id, item.source_family, item.direction,
            item.source_locale, item.target_locale, item.source_hash,
            PROMPT_VERSION, model,
        )
        pending.append(item)
    if limit is not None:
        pending = pending[:limit]

    started = time.time()
    done = failed = review = retry_calls = 0
    seen = 0
    interrupted = False

    def handle(res: JobResult) -> None:
        nonlocal done, failed, review, retry_calls
        if not res.ok:
            store.mark_attempt_failed(res.job_id, res.model, res.reasoning_effort,
                                      res.error or "unknown")
            failed += 1
            return
        store.mark_done(res.job_id, res.item.payload, res.output, res.checks,
                        res.passed, res.tokens_in, res.tokens_out,
                        res.reasoning_tokens, res.latency_ms,
                        cached_tokens=res.cached_tokens, model=res.model,
                        reasoning_effort=res.reasoning_effort)
        if res.passed:
            done += 1
            return
        # quality failure -> targeted Pro-thinking retranslation
        att = 0
        while (think_client is not None and att < max_think_retries
               and not res.passed):
            att += 1
            retry_calls += 1
            res2 = _translate_one(think_client, res.item, model)
            if res2.ok:
                store.mark_done(res2.job_id, res2.item.payload, res2.output,
                                res2.checks, res2.passed, res2.tokens_in,
                                res2.tokens_out, res2.reasoning_tokens,
                                res2.latency_ms, cached_tokens=res2.cached_tokens,
                                model=res2.model,
                                reasoning_effort=res2.reasoning_effort)
                res = res2
            else:
                store.mark_attempt_failed(res2.job_id, res2.model,
                                          res2.reasoning_effort,
                                          res2.error or "unknown")
                break
        if res.passed:
            done += 1
        else:
            store.mark_review(res.job_id)
            review += 1

    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_translate_one, client, item, model): item
                    for item in pending}
            for fut in as_completed(futs):
                res = fut.result()
                handle(res)
                seen += 1
                if progress:
                    progress(done + failed + review, len(pending), res)
                if progress_every and seen % progress_every == 0:
                    print(f"--- progress: {seen}/{len(pending)} processed "
                          f"(ok={done} review={review} fail={failed}) ---",
                          flush=True)
    except KeyboardInterrupt:
        interrupted = True  # everything stored so far is kept; rerun resumes

    elapsed = time.time() - started
    usage = client.usage.as_dict()
    think_usage = think_client.usage.as_dict() if think_client else {}
    return {
        "model": model,
        "workers": workers,
        "interrupted": interrupted,
        "requested": len(items),
        "skipped_cached": skipped_cached,
        "submitted": len(pending),
        "succeeded": done,
        "quality_review_queue": review,
        "api_failed": failed,
        "think_retry_calls": retry_calls,
        "elapsed_s": round(elapsed, 1),
        "usage_main": usage,
        "usage_think_retries": think_usage,
    }

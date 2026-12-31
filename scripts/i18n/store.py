"""SQLite job store: cache, resume, structured results, usage accounting.

A job is identified by (recipe_id, direction, source_hash, prompt_version,
model). Re-running the pipeline skips completed jobs (cache / 断点续传) and
retries failed ones. Outputs are structured JSON so the full-scale run can
replay them without regeneration.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    recipe_id INTEGER NOT NULL,
    dish_id INTEGER,
    source_family TEXT,
    direction TEXT NOT NULL,
    source_locale TEXT,
    target_locale TEXT,
    source_hash TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    tokens_in INTEGER,
    tokens_out INTEGER,
    reasoning_tokens INTEGER,
    latency_ms INTEGER,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_output (
    job_id TEXT PRIMARY KEY REFERENCES jobs(job_id),
    source_json TEXT NOT NULL,
    output_json TEXT NOT NULL,
    checks_json TEXT NOT NULL,
    checks_passed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS attempt_log (
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    attempt_n INTEGER NOT NULL,
    model TEXT NOT NULL,
    reasoning_effort TEXT,
    quality_passed INTEGER,
    tokens_in INTEGER,
    tokens_out INTEGER,
    reasoning_tokens INTEGER,
    cached_tokens INTEGER,
    latency_ms INTEGER,
    error TEXT,
    output_json TEXT,
    checks_json TEXT,
    created_at REAL NOT NULL,
    PRIMARY KEY (job_id, attempt_n)
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_recipe ON jobs(recipe_id);
"""


class JobStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.path))
        self.con.executescript(_SCHEMA)
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    # -- write ---------------------------------------------------------

    def upsert_pending(
        self,
        job_id: str,
        recipe_id: int,
        dish_id: int | None,
        source_family: str,
        direction: str,
        source_locale: str,
        target_locale: str,
        source_hash: str,
        prompt_version: str,
        model: str,
    ) -> None:
        now = time.time()
        self.con.execute(
            """INSERT INTO jobs (job_id, recipe_id, dish_id, source_family, direction,
                 source_locale, target_locale, source_hash, prompt_version, model,
                 status, attempts, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,'pending',0,?,?)
               ON CONFLICT(job_id) DO NOTHING""",
            (
                job_id,
                recipe_id,
                dish_id,
                source_family,
                direction,
                source_locale,
                target_locale,
                source_hash,
                prompt_version,
                model,
                now,
                now,
            ),
        )
        self.con.commit()

    def mark_done(
        self,
        job_id: str,
        source_json: dict,
        output_json: dict,
        checks_json: dict,
        checks_passed: bool,
        tokens_in: int,
        tokens_out: int,
        reasoning_tokens: int,
        latency_ms: int,
        cached_tokens: int = 0,
        model: str = "",
        reasoning_effort: str | None = None,
    ) -> None:
        now = time.time()
        with self.con:
            self.con.execute(
                """UPDATE jobs SET status='done', attempts=attempts+1, error=NULL,
                     tokens_in=?, tokens_out=?, reasoning_tokens=?, latency_ms=?,
                     updated_at=? WHERE job_id=?""",
                (tokens_in, tokens_out, reasoning_tokens, latency_ms, now, job_id),
            )
            self.con.execute(
                """INSERT OR REPLACE INTO job_output
                     (job_id, source_json, output_json, checks_json, checks_passed)
                   VALUES (?,?,?,?,?)""",
                (
                    job_id,
                    json.dumps(source_json, ensure_ascii=False),
                    json.dumps(output_json, ensure_ascii=False),
                    json.dumps(checks_json, ensure_ascii=False),
                    1 if checks_passed else 0,
                ),
            )
            att = self.con.execute(
                "SELECT COALESCE(MAX(attempt_n),0)+1 FROM attempt_log WHERE job_id=?",
                (job_id,)).fetchone()[0]
            self.con.execute(
                """INSERT OR REPLACE INTO attempt_log
                     (job_id, attempt_n, model, reasoning_effort, quality_passed,
                      tokens_in, tokens_out, reasoning_tokens, cached_tokens,
                      latency_ms, error, output_json, checks_json, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, att, model, reasoning_effort, 1 if checks_passed else 0,
                 tokens_in, tokens_out, reasoning_tokens, cached_tokens, latency_ms,
                 None, json.dumps(output_json, ensure_ascii=False),
                 json.dumps(checks_json, ensure_ascii=False), now),
            )

    def mark_review(self, job_id: str) -> None:
        self.con.execute(
            "UPDATE jobs SET status='review', updated_at=? WHERE job_id=?",
            (time.time(), job_id))
        self.con.commit()

    def mark_attempt_failed(
        self, job_id: str, model: str, reasoning_effort: str | None,
        error: str, tokens_in: int = 0, tokens_out: int = 0,
        reasoning_tokens: int = 0, cached_tokens: int = 0, latency_ms: int = 0,
    ) -> None:
        with self.con:
            self.con.execute(
                "UPDATE jobs SET status='failed', attempts=attempts+1, error=?, updated_at=? WHERE job_id=?",
                (error[:1000], time.time(), job_id))
            att = self.con.execute(
                "SELECT COALESCE(MAX(attempt_n),0)+1 FROM attempt_log WHERE job_id=?",
                (job_id,)).fetchone()[0]
            self.con.execute(
                """INSERT OR REPLACE INTO attempt_log
                     (job_id, attempt_n, model, reasoning_effort, quality_passed,
                      tokens_in, tokens_out, reasoning_tokens, cached_tokens,
                      latency_ms, error, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, att, model, reasoning_effort, None, tokens_in, tokens_out,
                 reasoning_tokens, cached_tokens, latency_ms, error[:1000], time.time()))

    def mark_failed(self, job_id: str, error: str) -> None:
        self.con.execute(
            "UPDATE jobs SET status='failed', attempts=attempts+1, error=?, updated_at=? WHERE job_id=?",
            (error[:1000], time.time(), job_id),
        )
        self.con.commit()

    # -- read ----------------------------------------------------------

    def is_done(self, job_id: str) -> bool:
        row = self.con.execute(
            "SELECT status FROM jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        return bool(row and row[0] == "done")

    def get_output(self, job_id: str) -> dict | None:
        row = self.con.execute(
            "SELECT source_json, output_json, checks_json, checks_passed FROM job_output WHERE job_id=?",
            (job_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "source": json.loads(row[0]),
            "output": json.loads(row[1]),
            "checks": json.loads(row[2]),
            "checks_passed": bool(row[3]),
        }

    def stats(self) -> dict:
        rows = self.con.execute(
            "SELECT status, COUNT(*), COALESCE(SUM(tokens_in),0), COALESCE(SUM(tokens_out),0),"
            " COALESCE(SUM(reasoning_tokens),0), COALESCE(SUM(latency_ms),0), COALESCE(SUM(attempts),0)"
            " FROM jobs GROUP BY status"
        ).fetchall()
        out = {"by_status": {}, "tokens_in": 0, "tokens_out": 0, "reasoning_tokens": 0,
               "attempts": 0, "latency_ms_total": 0, "jobs": 0}
        for status, n, ti, to, rt, lat, att in rows:
            out["by_status"][status] = n
            out["tokens_in"] += ti
            out["tokens_out"] += to
            out["reasoning_tokens"] += rt
            out["attempts"] += att
            out["latency_ms_total"] += lat
            out["jobs"] += n
        lat_rows = self.con.execute(
            "SELECT latency_ms FROM jobs WHERE status='done' AND latency_ms IS NOT NULL"
        ).fetchall()
        lats = sorted(r[0] for r in lat_rows)
        if lats:
            out["latency_ms_avg"] = round(sum(lats) / len(lats))
            out["latency_ms_p50"] = lats[len(lats) // 2]
            out["latency_ms_p95"] = lats[int(len(lats) * 0.95) - 1 if len(lats) > 1 else 0]
            out["latency_ms_max"] = lats[-1]
        return out

    def check_summary(self) -> dict:
        """Aggregate quality-check verdicts across completed jobs."""
        agg: dict[str, dict[str, int]] = {}
        for (cj,) in self.con.execute("SELECT checks_json FROM job_output").fetchall():
            checks = json.loads(cj)
            for name, res in checks.items():
                if name.startswith("_"):
                    continue
                st = res.get("status", "?") if isinstance(res, dict) else "?"
                agg.setdefault(name, {}).setdefault(st, 0)
                agg[name][st] += 1
        return agg

    def done_jobs(self) -> list[tuple[str, int]]:
        return self.con.execute(
            "SELECT job_id, recipe_id FROM jobs WHERE status='done' ORDER BY recipe_id"
        ).fetchall()

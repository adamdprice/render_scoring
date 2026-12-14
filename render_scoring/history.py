"""Append-only scoring history and OpenAI token usage."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ScoringHistory:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS score_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                contact_id TEXT,
                company_id TEXT,
                contact_name TEXT,
                company_name TEXT,
                jobtitle TEXT,
                path TEXT,
                prompt_version TEXT,
                rule_version TEXT,
                final_score INTEGER,
                base_score INTEGER,
                gate TEXT,
                priority_band TEXT,
                eligibility TEXT,
                eligibility_reason TEXT,
                target_industry TEXT,
                review_flags TEXT,
                components_json TEXT,
                labels_json TEXT,
                inputs_json TEXT,
                openai_json TEXT,
                read_only INTEGER,
                status TEXT
            )
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS token_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                contact_id TEXT,
                company_id TEXT,
                task TEXT,
                model TEXT,
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                total_tokens INTEGER,
                cache_hit INTEGER,
                prompt_version TEXT
            )
            """
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_runs_contact ON score_runs(contact_id)")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_runs_company ON score_runs(company_id)")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_runs_created ON score_runs(created_at)")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_usage_created ON token_usage(created_at)")
        self._db.commit()

    def record_run(self, payload: dict[str, Any]) -> int:
        cur = self._db.execute(
            """
            INSERT INTO score_runs (
                created_at, contact_id, company_id, contact_name, company_name, jobtitle, path,
                prompt_version, rule_version, final_score, base_score, gate, priority_band,
                eligibility, eligibility_reason, target_industry, review_flags, components_json,
                labels_json, inputs_json, openai_json, read_only, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.get("created_at") or _now(),
                payload.get("contact_id"),
                payload.get("company_id"),
                payload.get("contact_name"),
                payload.get("company_name"),
                payload.get("jobtitle"),
                payload.get("path"),
                payload.get("prompt_version"),
                payload.get("rule_version"),
                payload.get("final_score"),
                payload.get("base_score"),
                payload.get("gate"),
                payload.get("priority_band"),
                payload.get("eligibility"),
                payload.get("eligibility_reason"),
                payload.get("target_industry"),
                payload.get("review_flags"),
                json.dumps(payload.get("components") or {}),
                json.dumps(payload.get("labels") or {}),
                json.dumps(payload.get("inputs") or {}),
                json.dumps(payload.get("openai") or {}),
                1 if payload.get("read_only") else 0,
                payload.get("status") or "scored",
            ),
        )
        self._db.commit()
        return int(cur.lastrowid)

    def record_usage(self, payload: dict[str, Any]) -> None:
        self._db.execute(
            """
            INSERT INTO token_usage (
                created_at, contact_id, company_id, task, model,
                prompt_tokens, completion_tokens, total_tokens, cache_hit, prompt_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.get("created_at") or _now(),
                payload.get("contact_id"),
                payload.get("company_id"),
                payload.get("task"),
                payload.get("model"),
                int(payload.get("prompt_tokens") or 0),
                int(payload.get("completion_tokens") or 0),
                int(payload.get("total_tokens") or 0),
                1 if payload.get("cache_hit") else 0,
                payload.get("prompt_version"),
            ),
        )
        self._db.commit()

    def search_runs(
        self,
        *,
        query: str = "",
        limit: int = 50,
        contact_id: str | None = None,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[Any] = []
        if contact_id:
            clauses.append("contact_id = ?")
            params.append(contact_id)
        if query:
            like = f"%{query}%"
            clauses.append(
                "(contact_id LIKE ? OR company_id LIKE ? OR contact_name LIKE ? OR company_name LIKE ? OR jobtitle LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._db.execute(
            f"SELECT * FROM score_runs{where} ORDER BY id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_run(self, run_id: int) -> dict | None:
        row = self._db.execute("SELECT * FROM score_runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def usage_summary(self, days: int = 30) -> dict:
        rows = self._db.execute(
            """
            SELECT
                COUNT(*) AS calls,
                COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COALESCE(SUM(cache_hit), 0) AS cache_hits
            FROM token_usage
            WHERE created_at >= datetime('now', ?)
            """,
            (f"-{int(days)} days",),
        ).fetchone()
        by_task = self._db.execute(
            """
            SELECT task,
                   COUNT(*) AS calls,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens,
                   COALESCE(SUM(cache_hit), 0) AS cache_hits
            FROM token_usage
            WHERE created_at >= datetime('now', ?)
            GROUP BY task
            ORDER BY total_tokens DESC
            """,
            (f"-{int(days)} days",),
        ).fetchall()
        by_day = self._db.execute(
            """
            SELECT substr(created_at, 1, 10) AS day,
                   COUNT(*) AS calls,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage
            WHERE created_at >= datetime('now', ?)
            GROUP BY substr(created_at, 1, 10)
            ORDER BY day DESC
            """,
            (f"-{int(days)} days",),
        ).fetchall()
        return {
            "days": days,
            "calls": rows["calls"],
            "prompt_tokens": rows["prompt_tokens"],
            "completion_tokens": rows["completion_tokens"],
            "total_tokens": rows["total_tokens"],
            "cache_hits": rows["cache_hits"],
            "by_task": [dict(row) for row in by_task],
            "by_day": [dict(row) for row in by_day],
        }


def history_path_from_cache(cache_path: str) -> Path:
    return Path(cache_path).resolve().parent / "scoring_history.sqlite"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

"""Cache approved and proposed classifications so the same evidence is not resent."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


def evidence_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


class ClassificationCache:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS classifications (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self._db.commit()

    def get(self, cache_key: str) -> dict | None:
        row = self._db.execute(
            "SELECT payload FROM classifications WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def put(self, cache_key: str, payload: dict) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO classifications (cache_key, payload) VALUES (?, ?)",
            (cache_key, json.dumps(payload)),
        )
        self._db.commit()

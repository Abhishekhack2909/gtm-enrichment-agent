"""Lightweight SQLite TTL cache for enriched GoldenRecords."""

from __future__ import annotations

from contextlib import contextmanager
import sqlite3
import time
from pathlib import Path
from typing import Iterator, Optional

from gtm_enrichment.schemas import EnrichmentMode, GoldenRecord


class EnrichmentCache:
    """Thread-safe SQLite cache keyed by (domain, mode)."""

    def __init__(self, db_path: str, ttl_seconds: int = 86400) -> None:
        self.db_path = db_path
        self.ttl_seconds = ttl_seconds
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS enrichment_cache (
                    domain TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    PRIMARY KEY (domain, mode)
                )
                """
            )
            conn.commit()

    def get(self, domain: str, mode: EnrichmentMode) -> Optional[GoldenRecord]:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT record_json, expires_at FROM enrichment_cache WHERE domain = ? AND mode = ?",
                (domain, mode.value),
            ).fetchone()
        if not row:
            return None
        record_json, expires_at = row
        if now >= expires_at:
            return None
        return GoldenRecord.model_validate_json(record_json)

    def set(self, domain: str, mode: EnrichmentMode, record: GoldenRecord) -> None:
        # Cache only company facts; never persist person-level lead_email or email_validation.
        sanitized = record.model_copy(
            update={"lead_email": None, "email_validation": None}
        )
        expires_at = time.time() + self.ttl_seconds
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO enrichment_cache (domain, mode, record_json, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(domain, mode) DO UPDATE SET
                    record_json = excluded.record_json,
                    expires_at = excluded.expires_at
                """,
                (domain, mode.value, sanitized.model_dump_json(), expires_at),
            )
            conn.commit()

    def stats(self) -> dict[str, int]:
        now = time.time()
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM enrichment_cache").fetchone()[0]
            active = conn.execute(
                "SELECT COUNT(*) FROM enrichment_cache WHERE expires_at > ?",
                (now,),
            ).fetchone()[0]
        return {"total_entries": int(total), "active_entries": int(active)}

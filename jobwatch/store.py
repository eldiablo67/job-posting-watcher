"""SQLite state: which jobs were seen, and what each run did."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    location TEXT NOT NULL DEFAULT '',
    matched_keyword TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    fetched INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    new INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
"""


class Store:
    def __init__(self, db_path: str | Path):
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def known_urls(self) -> set[str]:
        rows = self.conn.execute("SELECT url FROM jobs").fetchall()
        return {row["url"] for row in rows}

    def insert_job(self, job: Job, now: str) -> bool:
        """Save a job. Returns True when it is new, False when it was already saved."""
        cur = self.conn.execute(
            """
            INSERT OR IGNORE INTO jobs
                (source, company, title, url, location, matched_keyword, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.source,
                job.company,
                job.title,
                job.url,
                job.location,
                job.matched_keyword,
                now,
                now,
            ),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def touch_job(self, url: str, now: str) -> None:
        self.conn.execute("UPDATE jobs SET last_seen = ? WHERE url = ?", (now, url))
        self.conn.commit()

    def record_run(
        self,
        source: str,
        started_at: str,
        finished_at: str,
        fetched: int,
        matched: int,
        new: int,
        error: str | None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO runs (source, started_at, finished_at, fetched, matched, new, error)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (source, started_at, finished_at, fetched, matched, new, error),
        )
        self.conn.commit()

    def list_jobs(
        self, company: str | None = None, keyword: str | None = None, limit: int = 100
    ) -> list[dict]:
        sql = "SELECT * FROM jobs"
        where, params = [], []
        if company:
            where.append("LOWER(company) LIKE ?")
            params.append(f"%{company.lower()}%")
        if keyword:
            where.append("(LOWER(title) LIKE ? OR LOWER(matched_keyword) LIKE ?)")
            params.extend([f"%{keyword.lower()}%", f"%{keyword.lower()}%"])
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY first_seen DESC, id DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def history(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def load_known_urls(db_path: str | Path) -> set[str]:
    """Read seen URLs without creating or changing the database (for --dry-run)."""
    path = Path(db_path)
    if not path.is_file():
        return set()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "jobs" not in tables:
            return set()
        return {r[0] for r in conn.execute("SELECT url FROM jobs")}
    finally:
        conn.close()

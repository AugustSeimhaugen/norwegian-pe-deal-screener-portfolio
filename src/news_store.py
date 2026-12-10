"""Disposable news cache, separate from business data and excluded from backups.

Every read/write rechecks current rights and purges expired/revoked rows. This
cannot erase externally made copies: never back up or sync the cache directory.
"""

import argparse
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from src.config import DATA_DIR
from src.news_matching import normalize_url
from src.news_models import Article, Match, NewsResult, SearchRequest, SearchResponse
from src.news_policy import (EMPTY_FRESH_HOURS, MATCH_POLICY_VERSION, PROVIDER_RIGHTS,
                             QUERY_POLICY_VERSION, SUCCESS_FRESH_HOURS)


NEWS_CACHE_PATH = DATA_DIR / "news_cache" / "news.sqlite3"
TABLES = ("news_search_runs", "news_result_snapshots", "news_search_hits", "news_match_reviews")
SCHEMA = """
CREATE TABLE IF NOT EXISTS news_search_runs (
    id TEXT PRIMARY KEY, provider TEXT NOT NULL, request_key TEXT NOT NULL,
    request_json TEXT NOT NULL, retrieved_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    rights_version TEXT NOT NULL, match_version TEXT NOT NULL, query_version TEXT NOT NULL,
    total INTEGER NOT NULL, incomplete INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS news_run_lookup ON news_search_runs(provider, request_key, retrieved_at);
CREATE TABLE IF NOT EXISTS news_result_snapshots (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES news_search_runs(id) ON DELETE CASCADE,
    normalized_url TEXT NOT NULL, content_hash TEXT NOT NULL, metadata_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS news_search_hits (
    run_id TEXT NOT NULL REFERENCES news_search_runs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL, snapshot_id TEXT NOT NULL REFERENCES news_result_snapshots(id) ON DELETE CASCADE,
    match_json TEXT NOT NULL, PRIMARY KEY(run_id, position)
);
CREATE TABLE IF NOT EXISTS news_match_reviews (
    run_id TEXT NOT NULL, position INTEGER NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('confirmed', 'rejected')),
    reviewed_at TEXT NOT NULL, reviewer TEXT NOT NULL,
    PRIMARY KEY(run_id, position),
    FOREIGN KEY(run_id, position) REFERENCES news_search_hits(run_id, position) ON DELETE CASCADE
);
"""


def utc(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("News timestamps must have a timezone.")
    return now.astimezone(timezone.utc)


def encoded(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def request_key(request: SearchRequest) -> str:
    return hashlib.sha256(encoded(asdict(request)).encode()).hexdigest()


class NewsStore:
    def __init__(self, path: Path = NEWS_CACHE_PATH, *, policies=None) -> None:
        self.path = Path(path)
        self.policies = PROVIDER_RIGHTS if policies is None else policies

    def rights(self, provider: str):
        if provider not in self.policies:
            raise PermissionError("Unknown news provider: no retention rights configured.")
        return self.policies[provider]

    @contextmanager
    def _connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("PRAGMA journal_mode=DELETE")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise sqlite3.DatabaseError("Unsupported news cache schema version.")
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version=1")
            with conn:
                yield conn
        finally:
            conn.close()

    def _purge(self, conn, now: datetime) -> None:
        now = utc(now)
        for row in conn.execute("SELECT * FROM news_search_runs").fetchall():
            rights = self.policies.get(row["provider"])
            stale_policy = (not rights or not rights.disk_cache or rights.retention_hours <= 0
                            or row["rights_version"] != rights.version
                            or row["match_version"] != MATCH_POLICY_VERSION
                            or row["query_version"] != QUERY_POLICY_VERSION)
            expired = datetime.fromisoformat(row["expires_at"]) <= now
            if rights:
                expired |= datetime.fromisoformat(row["retrieved_at"]) + timedelta(hours=rights.retention_hours) <= now
            if stale_policy or expired:
                conn.execute("DELETE FROM news_search_runs WHERE id=?", (row["id"],))

    def purge(self, *, now: datetime, provider: str | None = None, all_results: bool = False) -> None:
        """Expire results, or explicitly revoke one provider/all cached content."""
        if not self.path.exists():
            return
        with self._connection() as conn:
            self._purge(conn, now)
            if all_results:
                conn.execute("DELETE FROM news_search_runs")
            elif provider is not None:
                conn.execute("DELETE FROM news_search_runs WHERE provider=?", (provider,))

    def save(self, result: NewsResult, *, now: datetime) -> NewsResult:
        rights = self.rights(result.provider)
        if not rights.disk_cache or rights.retention_hours <= 0:
            raise PermissionError("This provider's results and derived decisions must not be persisted.")
        created = utc(result.retrieved_at)
        expires = created + timedelta(hours=rights.retention_hours)
        if result.rights_version != rights.version or expires <= utc(now) or created > utc(now):
            raise PermissionError("Expired or incompatible provider retention policy.")
        if len(result.matches) != len(result.response.articles):
            raise ValueError("Each result requires a matching explanation.")
        run_id = uuid4().hex
        with self._connection() as conn:
            self._purge(conn, now)
            conn.execute("INSERT INTO news_search_runs VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                run_id, result.provider, request_key(result.request), encoded(asdict(result.request)),
                created.isoformat(), expires.isoformat(), rights.version, MATCH_POLICY_VERSION,
                QUERY_POLICY_VERSION, result.response.total, int(result.response.incomplete),
            ))
            for position, (article, match) in enumerate(zip(result.response.articles, result.matches)):
                snapshot = uuid4().hex
                metadata = encoded(asdict(article))
                conn.execute("INSERT INTO news_result_snapshots VALUES (?,?,?,?,?)", (
                    snapshot, run_id, normalize_url(article.url), hashlib.sha256(metadata.encode()).hexdigest(), metadata,
                ))
                conn.execute("INSERT INTO news_search_hits VALUES (?,?,?,?)", (
                    run_id, position, snapshot, encoded(asdict(match)),
                ))
        return replace(result, run_id=run_id)

    def latest(self, provider: str, request: SearchRequest, *, now: datetime) -> NewsResult | None:
        # Run cleanup even if this provider has just been revoked.
        self.purge(now=now)
        rights = self.rights(provider)
        if not rights.disk_cache or not self.path.exists():
            return None
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM news_search_runs WHERE provider=? AND request_key=? ORDER BY retrieved_at DESC, rowid DESC LIMIT 1",
                (provider, request_key(request)),
            ).fetchone()
            if row is None:
                return None
            items = conn.execute("""SELECT s.metadata_json, h.match_json FROM news_search_hits h
                JOIN news_result_snapshots s ON s.id=h.snapshot_id WHERE h.run_id=? ORDER BY h.position""", (row["id"],)).fetchall()
            articles = tuple(Article(**json.loads(item["metadata_json"])) for item in items)
            matches = tuple(Match(**json.loads(item["match_json"])) for item in items)
            retrieved = datetime.fromisoformat(row["retrieved_at"])
            ttl = SUCCESS_FRESH_HOURS if articles else EMPTY_FRESH_HOURS
            return NewsResult(provider, request, SearchResponse(articles, row["total"], bool(row["incomplete"])),
                              matches, retrieved, row["rights_version"], row["id"], True,
                              utc(now) >= retrieved + timedelta(hours=ttl))

    def review(self, run_id: str | None, position: int, decision: str, *, now: datetime) -> None:
        if not run_id or not self.path.exists():
            raise PermissionError("Transient results cannot have persistent review decisions.")
        if decision not in ("confirmed", "rejected"):
            raise ValueError("Choose confirmed or rejected.")
        self.purge(now=now)
        with self._connection() as conn:
            hit = conn.execute("SELECT 1 FROM news_search_hits WHERE run_id=? AND position=?", (run_id, position)).fetchone()
            if not hit:
                raise PermissionError("Result expired or was revoked; search again before reviewing.")
            conn.execute("INSERT OR REPLACE INTO news_match_reviews VALUES (?,?,?,?,?)",
                         (run_id, position, decision, utc(now).isoformat(), "local_user"))

    def reviews(self, run_id: str | None, *, now: datetime) -> dict[int, str]:
        if not run_id or not self.path.exists():
            return {}
        self.purge(now=now)
        with self._connection() as conn:
            return {row["position"]: row["decision"] for row in conn.execute(
                "SELECT * FROM news_match_reviews WHERE run_id=?", (run_id,))}

    def row_counts(self) -> dict[str, int]:
        """Diagnostic counts, never returns content and never creates a database."""
        if not self.path.exists():
            return dict.fromkeys(TABLES, 0)
        with self._connection() as conn:
            return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Purge only the disposable news cache; never company data.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="Purge all news, e.g. before account termination.")
    group.add_argument("--provider", choices=tuple(PROVIDER_RIGHTS))
    args = parser.parse_args()
    NewsStore().purge(now=datetime.now(timezone.utc), provider=args.provider, all_results=args.all)
    print("News cache cleanup complete. Registry and financial data were not touched.")

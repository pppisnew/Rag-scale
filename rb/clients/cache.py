"""SQLite WAL-backed deterministic cache for embeddings and rerank scores."""

import hashlib
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Normalize text per PRD §2.4: NFKC, lowercase, single-space, strip."""
    import unicodedata

    normalized = unicodedata.normalize("NFKC", text).lower()
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def make_embed_key(model_id: str, text: str) -> str:
    """Build deterministic SHA-256 embedding cache key."""
    payload = f"{model_id}\x00{normalize_text(text)}".encode()
    return hashlib.sha256(payload).hexdigest()


def make_rerank_key(model_id: str, query: str, chunk_id: str, chunk_text: str) -> str:
    """Build deterministic SHA-256 rerank cache key."""
    chunk_hash = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()
    payload = f"{model_id}\x00{query}\x00{chunk_id}{chunk_hash}".encode()
    return hashlib.sha256(payload).hexdigest()


def make_embed_latency_key(model_id: str, query: str) -> str:
    """Build deterministic SHA-256 key for measured live query embedding latency."""
    payload = f"embed_query\x00{model_id}\x00{normalize_text(query)}".encode()
    return hashlib.sha256(payload).hexdigest()


def make_rerank_latency_key(model_id: str, query: str, chunk_ids: list[str]) -> str:
    """Build deterministic SHA-256 key for measured live rerank pool latency."""
    joined = ",".join(chunk_ids)
    payload = f"rerank_pool\x00{model_id}\x00{query}\x00{len(chunk_ids)}\x00{joined}".encode()
    return hashlib.sha256(payload).hexdigest()


class CacheStore:
    """Persistent SQLite WAL cache for embedding vectors and rerank scores."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir.expanduser()
        self.db_path = self.cache_dir / "cache.sqlite"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS embed_cache (
                    cache_key   TEXT PRIMARY KEY,
                    model_id    TEXT NOT NULL,
                    dim         INTEGER NOT NULL,
                    vec_blob    BLOB NOT NULL,
                    token_count INTEGER NOT NULL,
                    created_at  TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rerank_cache (
                    cache_key        TEXT PRIMARY KEY,
                    model_id         TEXT NOT NULL,
                    score            REAL NOT NULL,
                    query_tokens     INTEGER NOT NULL,
                    candidate_tokens INTEGER NOT NULL,
                    created_at       TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS latency_cache (
                    cache_key  TEXT PRIMARY KEY,
                    kind       TEXT NOT NULL,
                    model_id   TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def get_embedding(self, cache_key: str) -> tuple[np.ndarray, int] | None:
        """Fetch cached float32 vector and token count by key."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT dim, vec_blob, token_count FROM embed_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        dim, vec_blob, token_count = row
        vec = np.frombuffer(vec_blob, dtype="<f4", count=int(dim)).copy()
        return vec, int(token_count)

    def put_embedding(
        self, cache_key: str, model_id: str, vector: np.ndarray, token_count: int
    ) -> None:
        """Store normalized float32 embedding vector in cache."""
        arr = np.asarray(vector, dtype="<f4")
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO embed_cache
                (cache_key, model_id, dim, vec_blob, token_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cache_key, model_id, int(arr.size), arr.tobytes(), int(token_count), now),
            )

    def get_rerank(self, cache_key: str) -> tuple[float, int, int] | None:
        """Fetch cached rerank relevance score and token counts."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT score, query_tokens, candidate_tokens
                FROM rerank_cache WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        return float(row[0]), int(row[1]), int(row[2])

    def put_rerank(
        self,
        cache_key: str,
        model_id: str,
        score: float,
        query_tokens: int,
        candidate_tokens: int,
    ) -> None:
        """Store rerank relevance score in cache."""
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO rerank_cache
                (cache_key, model_id, score, query_tokens, candidate_tokens, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    model_id,
                    float(score),
                    int(query_tokens),
                    int(candidate_tokens),
                    now,
                ),
            )

    def get_latency(self, cache_key: str) -> float | None:
        """Fetch previously measured live API latency in milliseconds."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT latency_ms FROM latency_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return None if row is None else float(row[0])

    def put_latency(self, cache_key: str, kind: str, model_id: str, latency_ms: float) -> None:
        """Store measured live API latency in milliseconds."""
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO latency_cache
                (cache_key, kind, model_id, latency_ms, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cache_key, kind, model_id, float(latency_ms), now),
            )

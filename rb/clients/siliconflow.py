"""SiliconFlow client for BAAI/bge-m3 embeddings and BAAI/bge-reranker-v2-m3."""

import hashlib
from dataclasses import dataclass
from typing import Any

import numpy as np

from rb.clients.cache import CacheStore, make_embed_key, make_rerank_key
from rb.clients.http import post_json
from rb.config import ModelsConfig, RetryConfig
from rb.errors import APIUnavailableError, ExternalAPIError, ValidationError

EMBED_DIM = 1024
MAX_RERANK_SUB_BATCH = 20


@dataclass(frozen=True)
class EmbedResult:
    """Result returned by embedding batch or single-query calls."""

    vectors: np.ndarray
    token_counts: list[int]
    cache_hits: int
    is_placeholder: bool


@dataclass(frozen=True)
class RerankResult:
    """Result returned by rerank scoring calls."""

    scores: list[float]
    query_tokens: int
    candidate_tokens: int
    cache_hits: int
    available: bool
    degraded_reason: str | None = None


def placeholder_embedding(model_id: str, text: str, dim: int = EMBED_DIM) -> np.ndarray:
    """Create a deterministic normalized placeholder vector using blake2b."""
    chunks: list[bytes] = []
    counter = 0
    needed_bytes = dim * 4
    while sum(len(c) for c in chunks) < needed_bytes:
        digest = hashlib.blake2b(
            f"{model_id}\x00{counter}\x00{text}".encode(),
            digest_size=64,
        ).digest()
        chunks.append(digest)
        counter += 1
    raw = b"".join(chunks)[:needed_bytes]
    ints = np.frombuffer(raw, dtype=np.uint32).astype(np.float32)
    vec = (ints / 2147483647.5) - 1.0
    norm = float(np.linalg.norm(vec))
    return vec if norm == 0.0 else (vec / norm).astype(np.float32)


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    return vec if norm == 0.0 else (vec / norm).astype(np.float32)


class SiliconFlowClient:
    """Client wrapping SiliconFlow embeddings and rerank endpoints with SQLite caching."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str,
        models: ModelsConfig,
        retry: RetryConfig,
        cache: CacheStore | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.models = models
        self.retry = retry
        self.cache = cache

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise APIUnavailableError("SILICONFLOW_API_KEY is missing", code="ERR_API_KEY_MISSING")
        return {"Authorization": f"Bearer {self.api_key}"}

    def _embed_placeholder(self, texts: list[str]) -> EmbedResult:
        vecs = np.stack([placeholder_embedding(self.models.embed, t) for t in texts], axis=0)
        tokens = [max(1, len(t) // 4) for t in texts]
        return EmbedResult(vectors=vecs, token_counts=tokens, cache_hits=0, is_placeholder=True)

    def _fetch_embed_batch(self, batch: list[str]) -> tuple[list[np.ndarray], list[int]]:
        payload = {"model": self.models.embed, "input": batch, "encoding_format": "float"}
        resp = post_json(
            f"{self.base_url}/embeddings",
            payload,
            self._headers(),
            self.models.timeout_s,
            self.retry,
        )
        items = sorted(resp.get("data", []), key=lambda item: int(item["index"]))
        if len(items) != len(batch):
            raise APIUnavailableError("Embedding count mismatch from SiliconFlow")
        total_tokens = int(resp.get("usage", {}).get("total_tokens", 0))
        per_item_tok = max(1, total_tokens // len(batch)) if total_tokens else 1
        vectors: list[np.ndarray] = []
        for item in items:
            vec = np.asarray(item["embedding"], dtype=np.float32)
            if vec.size != EMBED_DIM:
                raise ValidationError(
                    f"Expected {EMBED_DIM}-dim embedding, got {vec.size}",
                    code="ERR_EMBED_DIM",
                )
            vectors.append(_l2_normalize(vec))
        return vectors, [per_item_tok for _ in batch]

    def embed(self, texts: list[str], *, bypass_cache: bool = False) -> EmbedResult:
        """Embed texts using cache when enabled, or deterministic placeholder if keyless."""
        if not texts:
            empty = np.zeros((0, EMBED_DIM), dtype=np.float32)
            return EmbedResult(empty, [], 0, not bool(self.api_key))
        if not self.api_key:
            return self._embed_placeholder(texts)
        results: list[np.ndarray | None] = [None] * len(texts)
        toks = [0] * len(texts)
        missing_idx: list[int] = []
        hits = 0
        for idx, text in enumerate(texts):
            key = make_embed_key(self.models.embed, text)
            cached = None if (bypass_cache or self.cache is None) else self.cache.get_embedding(key)
            if cached is not None:
                results[idx], toks[idx] = cached
                hits += 1
            else:
                missing_idx.append(idx)
        self._fill_missing_embeddings(texts, missing_idx, results, toks, hits)
        matrix = np.stack([v for v in results if v is not None], axis=0)
        return EmbedResult(matrix, toks, hits, is_placeholder=False)

    def _fill_missing_embeddings(
        self,
        texts: list[str],
        missing_idx: list[int],
        results: list[np.ndarray | None],
        toks: list[int],
        hits: int,
    ) -> None:
        bs = max(1, self.models.batch_size)
        completed = 0
        for start in range(0, len(missing_idx), bs):
            batch_indices = missing_idx[start : start + bs]
            batch_texts = [texts[i] for i in batch_indices]
            try:
                vecs, batch_toks = self._fetch_embed_batch(batch_texts)
            except ExternalAPIError as exc:
                exc.details.update(
                    {
                        "completed_items": hits + completed,
                        "total_items": len(texts),
                        "cache_hits": hits,
                        "resumable": True,
                    }
                )
                raise
            for idx, vec, tok in zip(batch_indices, vecs, batch_toks, strict=True):
                results[idx] = vec
                toks[idx] = tok
                if self.cache is not None:
                    self.cache.put_embedding(
                        make_embed_key(self.models.embed, texts[idx]), self.models.embed, vec, tok
                    )
            completed += len(batch_indices)

    def _fetch_rerank(
        self, query: str, docs: list[tuple[str, str]]
    ) -> tuple[list[float], int, int]:
        payload: dict[str, Any] = {
            "model": self.models.rerank,
            "query": query,
            "documents": [text for _, text in docs],
            "top_n": len(docs),
            "return_documents": False,
        }
        resp = post_json(
            f"{self.base_url}/rerank", payload, self._headers(), self.models.timeout_s, self.retry
        )
        scores = [0.0] * len(docs)
        for item in resp.get("results", []):
            scores[int(item["index"])] = float(item["relevance_score"])
        tokens = resp.get("meta", {}).get("tokens", {})
        q_tok = int(tokens.get("input_tokens", max(1, len(query) // 4)))
        c_tok = sum(max(1, len(text) // 4) for _, text in docs)
        return scores, q_tok, c_tok

    def _fill_missing_reranks(
        self,
        query: str,
        docs: list[tuple[str, str]],
        missing: list[int],
        scores: list[float],
        hits: int,
    ) -> tuple[int, int]:
        sub_batch = max(1, min(self.models.batch_size, MAX_RERANK_SUB_BATCH))
        q_tok_max, c_tok_added, completed = 0, 0, 0
        for start in range(0, len(missing), sub_batch):
            batch_indices = missing[start : start + sub_batch]
            miss_docs = [docs[i] for i in batch_indices]
            try:
                fetched, q_t, _ = self._fetch_rerank(query, miss_docs)
            except ExternalAPIError as exc:
                exc.details.update(
                    {
                        "completed_pairs": hits + completed,
                        "total_pairs": len(docs),
                        "cache_hits": hits,
                        "resumable": True,
                    }
                )
                raise
            q_tok_max = max(q_tok_max, q_t)
            for idx, score in zip(batch_indices, fetched, strict=True):
                chunk_id, text = docs[idx]
                c_tok = max(1, len(text) // 4)
                c_tok_added += c_tok
                scores[idx] = score
                if self.cache is not None:
                    self.cache.put_rerank(
                        make_rerank_key(self.models.rerank, query, chunk_id, text),
                        self.models.rerank,
                        score,
                        q_t,
                        c_tok,
                    )
            completed += len(batch_indices)
        return q_tok_max, c_tok_added

    def rerank(
        self,
        query: str,
        docs: list[tuple[str, str]],
        *,
        bypass_cache: bool = False,
        degrade_on_error: bool = False,
    ) -> RerankResult:
        """Score (query, chunk_text) pairs with sub-batch SQLite caching and safe degradation."""
        if not self.api_key:
            return RerankResult([], 0, 0, 0, available=False, degraded_reason="ERR_API_KEY_MISSING")
        if not docs:
            return RerankResult([], 0, 0, 0, available=True)
        scores = [0.0] * len(docs)
        missing: list[int] = []
        hits, q_tok_total, c_tok_total = 0, 0, 0
        for idx, (chunk_id, text) in enumerate(docs):
            key = make_rerank_key(self.models.rerank, query, chunk_id, text)
            cached = None if (bypass_cache or self.cache is None) else self.cache.get_rerank(key)
            if cached is not None:
                scores[idx], q_t, c_t = cached
                q_tok_total = max(q_tok_total, q_t)
                c_tok_total += c_t
                hits += 1
            else:
                missing.append(idx)
        if missing:
            try:
                q_t, c_t = self._fill_missing_reranks(query, docs, missing, scores, hits)
                q_tok_total = max(q_tok_total, q_t)
                c_tok_total += c_t
            except ExternalAPIError as exc:
                if degrade_on_error:
                    return RerankResult(
                        [],
                        0,
                        0,
                        hits,
                        available=False,
                        degraded_reason=f"{exc.code}: {exc.message}",
                    )
                raise
        return RerankResult(scores, q_tok_total, c_tok_total, hits, available=True)

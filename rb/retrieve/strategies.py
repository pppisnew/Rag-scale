"""Retrieval strategy runners S0 (BM25), S1 (Dense), S2 (RRF), and S3 (Rerank)."""

from dataclasses import dataclass

import numpy as np

from rb.clients.siliconflow import SiliconFlowClient
from rb.errors import ValidationError
from rb.index.bm25 import BM25Index
from rb.index.dense import DenseIndex
from rb.retrieve.rrf import rrf_fuse
from rb.retrieve.types import Hit


@dataclass(frozen=True)
class StrategyOutput:
    """Output of a single strategy query execution."""

    hits: list[Hit]
    available: bool
    query_tokens: int = 0
    candidate_tokens: int = 0
    cache_hits: int = 0
    degraded_reason: str | None = None


def _to_hits(pairs: list[tuple[str, float]]) -> list[Hit]:
    return [Hit(chunk_id=cid, score=score, rank=idx) for idx, (cid, score) in enumerate(pairs, 1)]


def run_s0(bm25: BM25Index, query: str, top_k: int) -> StrategyOutput:
    """Execute S0 sparse BM25 retrieval."""
    return StrategyOutput(hits=_to_hits(bm25.search(query, top_k)), available=True)


def run_s1_from_vector(dense: DenseIndex, query_vec: np.ndarray, top_k: int) -> StrategyOutput:
    """Execute S1 dense retrieval using a precomputed query vector."""
    return StrategyOutput(hits=_to_hits(dense.search_vector(query_vec, top_k)), available=True)


def run_s1_live(
    dense: DenseIndex,
    client: SiliconFlowClient,
    query: str,
    top_k: int,
    *,
    allow_placeholder: bool,
    bypass_cache: bool = False,
) -> StrategyOutput:
    """Encode query live and run S1 dense retrieval."""
    emb = client.embed([query], bypass_cache=bypass_cache)
    if emb.is_placeholder and not allow_placeholder:
        raise ValidationError(
            "Placeholder query embedding forbidden when API key is configured",
            code="ERR_PLACEHOLDER_FORBIDDEN",
        )
    q_tokens = emb.token_counts[0] if emb.token_counts else 0
    return StrategyOutput(
        hits=_to_hits(dense.search_vector(emb.vectors[0], top_k)),
        available=True,
        query_tokens=q_tokens,
        cache_hits=emb.cache_hits,
    )


def run_s2_from_hits(
    s0_pool: list[Hit],
    s1_pool: list[Hit],
    *,
    rrf_k: int,
    top_k: int,
) -> StrategyOutput:
    """Execute S2 RRF fusion from precomputed S0 and S1 recall pools."""
    fused = rrf_fuse([s0_pool, s1_pool], rrf_k=rrf_k, top_k=top_k)
    return StrategyOutput(hits=fused, available=True)


def run_s3_from_pool(
    query: str,
    s2_pool: list[Hit],
    chunk_text_map: dict[str, str],
    client: SiliconFlowClient,
    *,
    rerank_pool: int,
    top_k: int,
    bypass_cache: bool = False,
    degrade_on_error: bool = False,
) -> StrategyOutput:
    """Execute S3 cross-encoder reranking strictly within top rerank_pool of S2."""
    pool_hits = s2_pool[:rerank_pool]
    docs = [(hit.chunk_id, chunk_text_map[hit.chunk_id]) for hit in pool_hits]
    rr = client.rerank(
        query,
        docs,
        bypass_cache=bypass_cache,
        degrade_on_error=degrade_on_error,
    )
    if not rr.available:
        return StrategyOutput(
            hits=[],
            available=False,
            cache_hits=rr.cache_hits,
            degraded_reason=rr.degraded_reason,
        )
    scored = sorted(
        ((docs[i][0], rr.scores[i]) for i in range(len(docs))),
        key=lambda item: (-item[1], item[0]),
    )[:top_k]
    return StrategyOutput(
        hits=_to_hits(scored),
        available=True,
        query_tokens=rr.query_tokens,
        candidate_tokens=rr.candidate_tokens,
        cache_hits=rr.cache_hits,
    )

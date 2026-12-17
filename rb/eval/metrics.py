"""Retrieval evaluation metrics with overlap-deduplicated gain per PRD §2.4."""

import math
from typing import Any

from rb.clients.cache import normalize_text
from rb.retrieve.types import Hit


def find_matched_golds(chunk_text: str, golds: list[str]) -> list[int]:
    """Return 0-based indices of normalized golds appearing as substrings in chunk_text."""
    c_norm = normalize_text(chunk_text)
    if not c_norm:
        return []
    return [
        idx
        for idx, gold in enumerate(golds)
        if (gn := normalize_text(gold)) and gn in c_norm
    ]


def score_query(
    hits: list[Hit],
    chunk_text_map: dict[str, str],
    golds: list[str],
    *,
    k: int,
) -> dict[str, float]:
    """Compute recall@k, mrr@k, and ndcg@k with deduplicated first-hit gold gain."""
    g_norms = [normalize_text(g) for g in golds if normalize_text(g)]
    if not g_norms or k <= 0:
        return {"recall": 0.0, "mrr": 0.0, "ndcg": 0.0}

    seen_golds: set[int] = set()
    first_rank: int | None = None
    dcg = 0.0
    for rank_idx, hit in enumerate(hits[:k], start=1):
        matched = set(find_matched_golds(chunk_text_map.get(hit.chunk_id, ""), g_norms))
        if matched and first_rank is None:
            first_rank = rank_idx
        new_hits = matched - seen_golds
        if new_hits:
            dcg += 1.0 / math.log2(rank_idx + 1)
            seen_golds.update(new_hits)

    denom_k = min(len(g_norms), k)
    recall = min(1.0, len(seen_golds) / denom_k) if denom_k > 0 else 0.0
    mrr = (1.0 / first_rank) if first_rank is not None else 0.0
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, denom_k + 1))
    ndcg = (dcg / idcg) if idcg > 0 else 0.0
    return {"recall": recall, "mrr": mrr, "ndcg": ndcg}


def evaluate_query_rows(
    hits: list[Hit],
    chunk_text_map: dict[str, str],
    golds: list[str],
    *,
    ks: tuple[int, ...] = (5, 10),
) -> dict[str, Any]:
    """Evaluate all configured cutoffs for one query."""
    out: dict[str, Any] = {}
    for k in ks:
        scores = score_query(hits, chunk_text_map, golds, k=k)
        out[f"recall@{k}"] = scores["recall"]
        out[f"mrr@{k}"] = scores["mrr"]
        out[f"ndcg@{k}"] = scores["ndcg"]
    return out

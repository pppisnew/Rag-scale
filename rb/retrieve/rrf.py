"""Reciprocal Rank Fusion (RRF) deduplicated strictly by chunk_id."""

from rb.retrieve.types import Hit


def rrf_fuse(
    rank_lists: list[list[Hit]],
    *,
    rrf_k: int = 60,
    top_k: int = 10,
) -> list[Hit]:
    """Fuse multiple ranked Hit lists using 1 / (rrf_k + rank) per chunk_id."""
    if top_k <= 0:
        return []
    scores: dict[str, float] = {}
    for hits in rank_lists:
        for hit in hits:
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + hit.rank)
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top_k]
    return [Hit(chunk_id=cid, score=score, rank=idx) for idx, (cid, score) in enumerate(ordered, 1)]

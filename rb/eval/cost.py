"""Dual-column cost calculation (theoretical commercial price vs actual paid cost)."""

import json
from pathlib import Path
from typing import Any

from rb.errors import ConfigError


def load_pricing(path: Path) -> dict[str, Any]:
    """Load and validate pricing.json metadata and per-model unit prices."""
    if not path.is_file():
        raise ConfigError(f"Pricing file not found: {path}", code="ERR_CONFIG_NOT_FOUND")
    data = json.loads(path.read_text(encoding="utf-8"))
    if "models" not in data or not isinstance(data["models"], dict):
        raise ConfigError("Invalid pricing.json: missing 'models' map", code="ERR_CONFIG_INVALID")
    return data


def compute_cost_row(
    *,
    strategy: str,
    chunk_budget: int,
    query_tokens: int,
    candidate_tokens: int,
    embed_price_per_1m: float,
    rerank_price_per_1m: float,
    paid_query_tokens: int,
    paid_candidate_tokens: int,
    n_queries: int = 1,
) -> dict[str, Any]:
    """Compute theoretical and actual paid cost per 1,000 queries in CNY.

    ``query_tokens`` and ``candidate_tokens`` are totals accumulated across ``n_queries`` queries.
    """
    denom = max(int(n_queries), 1) * 1000.0
    theory = (
        (query_tokens * embed_price_per_1m) + (candidate_tokens * rerank_price_per_1m)
    ) / denom
    paid = (
        (paid_query_tokens * embed_price_per_1m) + (paid_candidate_tokens * rerank_price_per_1m)
    ) / denom
    return {
        "strategy": strategy,
        "chunk_budget": chunk_budget,
        "query_tokens": query_tokens,
        "candidate_tokens": candidate_tokens,
        "theory_cost_per_1k": round(theory, 4),
        "paid_cost_per_1k": round(paid, 4),
    }

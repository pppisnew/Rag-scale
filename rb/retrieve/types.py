"""Shared retrieval result types."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Hit:
    """Single ranked retrieval result."""

    chunk_id: str
    score: float
    rank: int

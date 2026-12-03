"""Local brute-force cosine similarity vector index."""

from typing import Any

import numpy as np

from rb.clients.siliconflow import EMBED_DIM, SiliconFlowClient
from rb.errors import IndexUnavailableError, ValidationError


class DenseIndex:
    """In-memory L2-normalized embedding matrix for exact cosine similarity."""

    def __init__(
        self,
        chunk_ids: list[str],
        matrix: np.ndarray,
        *,
        is_placeholder: bool,
    ) -> None:
        if matrix.ndim != 2 or (matrix.shape[0] > 0 and matrix.shape[1] != EMBED_DIM):
            raise IndexUnavailableError(f"Invalid dense matrix shape: {matrix.shape}")
        self.chunk_ids = chunk_ids
        self.matrix = matrix.astype(np.float32, copy=False)
        self.is_placeholder = is_placeholder

    @classmethod
    def build(
        cls,
        chunks: list[dict[str, Any]],
        client: SiliconFlowClient,
        *,
        allow_placeholder: bool,
    ) -> "DenseIndex":
        """Encode all chunks via SiliconFlowClient and enforce placeholder guard."""
        chunk_ids = [str(c["chunk_id"]) for c in chunks]
        texts = [str(c["text"]) for c in chunks]
        res = client.embed(texts)
        if res.is_placeholder and not allow_placeholder:
            raise ValidationError(
                "Placeholder embeddings are forbidden when API key is configured",
                code="ERR_PLACEHOLDER_FORBIDDEN",
            )
        return cls(chunk_ids, res.vectors, is_placeholder=res.is_placeholder)

    def search_vector(self, query_vec: np.ndarray, top_k: int) -> list[tuple[str, float]]:
        """Search by normalized dot product descending, tie-breaking on chunk_id ascending."""
        if not self.chunk_ids or top_k <= 0:
            return []
        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        if q.size != EMBED_DIM:
            raise ValidationError(
                f"Expected {EMBED_DIM}-dim query vector, got {q.size}",
                code="ERR_EMBED_DIM",
            )
        sims = self.matrix @ q
        ranked = sorted(
            zip(self.chunk_ids, sims.tolist(), strict=True),
            key=lambda item: (-float(item[1]), item[0]),
        )
        return [(cid, float(score)) for cid, score in ranked[:top_k]]

"""Hand-written Okapi BM25 index with jieba/CJK-bigram tokenization."""

import math
import re
import warnings
from collections import Counter
from typing import Any

try:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=SyntaxWarning)
        import jieba as _jieba
except ImportError:  # pragma: no cover - optional fallback
    _jieba = None

_ASCII_WORD_RE = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def active_segmenter_name() -> str:
    """Return active CJK segmenter implementation name."""
    return "jieba" if _jieba is not None else "cjk_bigram"


def tokenize(text: str) -> list[str]:
    """Tokenize text into lowercase ASCII words and jieba/bigram CJK tokens."""
    if not text:
        return []
    lowered = text.lower()
    tokens = _ASCII_WORD_RE.findall(lowered)
    for run in _CJK_RUN_RE.findall(lowered):
        if _jieba is not None:
            tokens.extend(tok.strip() for tok in _jieba.lcut(run) if tok.strip())
        elif len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


class BM25Index:
    """In-memory Okapi BM25 inverted index."""

    def __init__(
        self,
        chunk_ids: list[str],
        doc_tfs: list[Counter[str]],
        doc_lens: list[int],
        idf: dict[str, float],
        avgdl: float,
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.chunk_ids = chunk_ids
        self.doc_tfs = doc_tfs
        self.doc_lens = doc_lens
        self.idf = idf
        self.avgdl = avgdl
        self.k1 = k1
        self.b = b
        self.postings: dict[str, list[int]] = {}
        for doc_idx, tf in enumerate(doc_tfs):
            for term in tf:
                self.postings.setdefault(term, []).append(doc_idx)

    @classmethod
    def build(
        cls, chunks: list[dict[str, Any]], *, k1: float = 1.5, b: float = 0.75
    ) -> "BM25Index":
        """Build BM25 index over chunk dicts with chunk_id and text."""
        chunk_ids = [str(c["chunk_id"]) for c in chunks]
        doc_tfs = [Counter(tokenize(str(c["text"]))) for c in chunks]
        doc_lens = [sum(tf.values()) for tf in doc_tfs]
        n_docs = len(chunks)
        avgdl = (sum(doc_lens) / n_docs) if n_docs else 0.0
        df: Counter[str] = Counter()
        for tf in doc_tfs:
            df.update(tf.keys())
        idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }
        return cls(chunk_ids, doc_tfs, doc_lens, idf, avgdl, k1=k1, b=b)

    def search(self, query: str, top_k: int) -> list[tuple[str, float]]:
        """Score query terms and return top_k (chunk_id, score) pairs."""
        if not self.chunk_ids or top_k <= 0:
            return []
        q_tokens = tokenize(query)
        scores: dict[int, float] = {}
        avgdl = self.avgdl or 1.0
        for term in q_tokens:
            term_idf = self.idf.get(term)
            if term_idf is None:
                continue
            for doc_idx in self.postings.get(term, ()):
                tf = self.doc_tfs[doc_idx][term]
                dl = self.doc_lens[doc_idx]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / avgdl))
                score = term_idf * (tf * (self.k1 + 1.0)) / denom
                scores[doc_idx] = scores.get(doc_idx, 0.0) + score
        ranked = sorted(
            ((self.chunk_ids[idx], sc) for idx, sc in scores.items()),
            key=lambda item: (-item[1], item[0]),
        )
        return ranked[:top_k]

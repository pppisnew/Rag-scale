"""Unit tests for Okapi BM25 (3 hand-calculated cases) and RRF fusion (4 cases)."""

import math

import pytest

from rb.index.bm25 import BM25Index
from rb.retrieve.rrf import rrf_fuse
from rb.retrieve.types import Hit


def test_bm25_single_doc_single_word() -> None:
    chunks = [{"chunk_id": "d#0000", "text": "alpha"}]
    idx = BM25Index.build(chunks)
    hits = idx.search("alpha", top_k=5)
    assert len(hits) == 1
    assert hits[0][0] == "d#0000"
    expected_idf = math.log(1.0 + (1 - 1 + 0.5) / (1 + 0.5))
    expected_score = expected_idf * (1 * 2.5) / (1 + 1.5 * (1 - 0.75 + 0.75 * 1.0))
    assert pytest.approx(expected_score, abs=1e-9) == hits[0][1]


def test_bm25_two_docs_term_frequency_difference() -> None:
    chunks = [
        {"chunk_id": "d#0000", "text": "apple banana"},
        {"chunk_id": "d#0001", "text": "apple apple"},
    ]
    idx = BM25Index.build(chunks)
    hits = idx.search("apple", top_k=5)
    assert [cid for cid, _ in hits] == ["d#0001", "d#0000"]
    assert hits[0][1] > hits[1][1]


def test_bm25_long_document_length_penalty_and_tiebreak() -> None:
    chunks = [
        {"chunk_id": "b#0000", "text": "target " + "filler " * 20},
        {"chunk_id": "a#0000", "text": "target filler"},
    ]
    idx = BM25Index.build(chunks)
    hits = idx.search("target", top_k=5)
    assert hits[0][0] == "a#0000"
    assert hits[0][1] > hits[1][1]

    tie_chunks = [
        {"chunk_id": "doc#0002", "text": "same word"},
        {"chunk_id": "doc#0001", "text": "same word"},
    ]
    tie_idx = BM25Index.build(tie_chunks)
    assert [cid for cid, _ in tie_idx.search("same", top_k=5)] == ["doc#0001", "doc#0002"]


def test_rrf_empty_when_no_hits() -> None:
    assert rrf_fuse([[], []], rrf_k=60, top_k=10) == []


def test_rrf_single_source_only() -> None:
    s0 = [Hit("d#0001", 2.0, 1), Hit("d#0002", 1.0, 2)]
    fused = rrf_fuse([s0, []], rrf_k=60, top_k=10)
    assert [h.chunk_id for h in fused] == ["d#0001", "d#0002"]
    assert pytest.approx(1.0 / 61.0, abs=1e-9) == fused[0].score


def test_rrf_two_sources_different_ranks() -> None:
    s0 = [Hit("a#0000", 5.0, 1), Hit("b#0000", 4.0, 2)]
    s1 = [Hit("b#0000", 0.9, 1), Hit("c#0000", 0.8, 2)]
    fused = rrf_fuse([s0, s1], rrf_k=60, top_k=10)
    assert fused[0].chunk_id == "b#0000"
    assert pytest.approx(1.0 / 62.0 + 1.0 / 61.0, abs=1e-9) == fused[0].score


def test_rrf_identical_text_different_chunk_ids_scored_separately() -> None:
    s0 = [Hit("doc#0001", 2.0, 1), Hit("doc#0002", 1.5, 2)]
    s1 = [Hit("doc#0002", 0.9, 1), Hit("doc#0001", 0.8, 2)]
    fused = rrf_fuse([s0, s1], rrf_k=60, top_k=10)
    assert len(fused) == 2
    assert [h.chunk_id for h in fused] == ["doc#0001", "doc#0002"]
    assert pytest.approx(fused[0].score, abs=1e-9) == fused[1].score

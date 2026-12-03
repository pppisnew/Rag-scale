"""Unit tests for corpus cleaning, heading-aware chunking, and query validation."""

from rb.corpus.chunk import chunk_document, count_tokens
from rb.corpus.clean import clean_markdown
from rb.corpus.validate import validate_queries


def test_clean_markdown_preserves_headings_and_code_blocks() -> None:
    raw = (
        "## API[](https://x.io#api \"Direct link to API\")\n\n"
        "Table of contents\n"
        "Previous\n"
        "tiny\n"
        "```python\n"
        "x = 1\n"
        "return x\n"
        "```\n"
        "This is a valid explanatory sentence longer than fifteen chars.\n"
    )
    cleaned, stats = clean_markdown(raw)
    assert "Direct link to" not in cleaned
    assert "## API" in cleaned
    assert "x = 1" in cleaned
    assert "return x" in cleaned
    assert "Table of contents" not in cleaned
    assert "tiny" not in cleaned
    assert stats["fffd_count"] == 0


def test_chunk_document_respects_budget_decimals_and_versions() -> None:
    doc = {
        "doc_id": "sample",
        "text": (
            "# Intro\n"
            "FastAPI 0.95.0 requires average similarity at least 0.9. "
            + " ".join(f"Sentence number {i} explains retrieval behavior." for i in range(60))
        ),
    }
    chunks = chunk_document(doc, budget=256, overlap_ratio=0.125, min_tokens=20)
    assert len(chunks) >= 2
    assert all(c["n_tokens"] <= 256 for c in chunks)
    assert all(c["n_tokens"] >= 20 for c in chunks)
    assert any("0.95.0" in c["text"] and "0.9." in c["text"] for c in chunks)
    assert len({c["text"] for c in chunks}) == len(chunks)
    assert [c["chunk_id"] for c in chunks] == [f"sample#{i:04d}" for i in range(len(chunks))]


def test_chunk_document_hard_splits_oversized_single_sentence() -> None:
    doc = {"doc_id": "long", "text": "# H1\n" + " ".join(f"tok{i}" for i in range(400))}
    chunks = chunk_document(doc, budget=128, overlap_ratio=0.125, min_tokens=20)
    assert len(chunks) >= 2
    assert all(count_tokens(c["text"]) <= 128 for c in chunks)


def test_validate_queries_catches_lcs_and_missing() -> None:
    doc_text = "# Guide\nChunking splits long documents into searchable units for retrieval."
    corpus = [{"doc_id": "g", "text": doc_text}]
    chunks = {256: [{"chunk_id": "g#0000", "text": doc_text}]}

    ok = validate_queries(
        [
            {
                "qid": "q1",
                "query": "How are large texts broken down before searching?",
                "gold": ["splits long documents into searchable units"],
            }
        ],
        corpus,
        chunks,
    )
    assert ok["valid"] is True

    bad_lcs = validate_queries(
        [
            {
                "qid": "q1",
                "query": "splits long documents into searchable units?",
                "gold": ["splits long documents into searchable units"],
            }
        ],
        corpus,
        chunks,
    )
    assert bad_lcs["valid"] is False
    assert any("LCS" in issue for issue in bad_lcs["issues"])

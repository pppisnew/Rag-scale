"""Unit tests for corpus cleaning, heading-aware chunking, and query validation."""

from pathlib import Path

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


def test_clean_markdown_strips_permanent_links_and_normalizes_setext() -> None:
    from rb.corpus.clean import count_top_level_sections

    raw = (
        "Main Title\n"
        "==========\n\n"
        "## Overview[¶](https://fastapi.tiangolo.com/tutorial/#overview \"Permanent link\")\n\n"
        "Sub Section\n"
        "-----------\n\n"
        "```markdown\n"
        "Not A Heading\n"
        "-------------\n"
        "```\n"
        "This explanatory sentence has enough characters to remain intact.\n"
    )
    cleaned, _ = clean_markdown(raw)
    assert "# Main Title" in cleaned
    assert "## Overview" in cleaned
    assert "Permanent link" not in cleaned
    assert "## Sub Section" in cleaned
    assert "Not A Heading\n-------------" in cleaned
    assert count_top_level_sections(cleaned) == 2


def test_count_top_level_sections_variants() -> None:
    from rb.corpus.clean import count_top_level_sections

    assert count_top_level_sections("## One\ntext\n## Two\ntext\n") == 2
    assert count_top_level_sections("# Root\n## A\n## B\n### B1\n") == 2
    assert count_top_level_sections("# Only One\ntext\n") == 1
    assert count_top_level_sections("plain text without headings\n") == 0


def _make_valid_corpus_and_report(n_en: int = 22, n_zh: int = 13) -> tuple[list[dict], dict]:
    corpus: list[dict] = []
    report_docs: list[dict] = []
    total_docs = n_en + n_zh
    per_doc_chars = 8000
    for idx in range(total_docs):
        lang = "en" if idx < n_en else "zh"
        body = (
            f"## Section One {idx}\n"
            + ("Technical content for retrieval benchmark testing. " * 80)
            + f"\n## Section Two {idx}\n"
            + ("Additional section content to exceed three thousand chars. " * 80)
        )[:per_doc_chars]
        doc_id = f"doc-{idx:02d}"
        corpus.append(
            {
                "doc_id": doc_id,
                "title": f"Doc {idx}",
                "url": f"https://example.com/{doc_id}",
                "lang": lang,
                "char_count": len(body),
                "fetched_at": "2026-12-04T12:00:00+08:00",
                "text": body,
            }
        )
        report_docs.append(
            {
                "doc_id": doc_id,
                "before_chars": len(body) + 200,
                "after_chars": len(body),
                "reduction_pct": 2.44,
                "fffd_count": 0,
                "direct_link_count": 0,
                "top_level_sections": 2,
            }
        )
    report = {
        "formula": "fffd_ratio = total_fffd_count / total_after_chars",
        "total_docs": total_docs,
        "total_before_chars": total_docs * (per_doc_chars + 200),
        "total_after_chars": total_docs * per_doc_chars,
        "total_reduction_pct": 2.44,
        "total_fffd_count": 0,
        "fffd_ratio": 0.0,
        "docs": report_docs,
    }
    return corpus, report


def test_validate_corpus_passes_and_catches_failures() -> None:
    from rb.corpus.validate import validate_corpus

    corpus, report = _make_valid_corpus_and_report()
    res = validate_corpus(corpus, report)
    assert res["valid"] is True
    assert res["doc_count"] == 35

    short_corpus, short_report = _make_valid_corpus_and_report()
    short_corpus[0]["text"] = "## A\ntoo short\n## B\ntext"
    short_corpus[0]["char_count"] = len(short_corpus[0]["text"])
    assert validate_corpus(short_corpus, short_report)["valid"] is False

    dup_corpus, dup_report = _make_valid_corpus_and_report()
    dup_corpus[1]["doc_id"] = dup_corpus[0]["doc_id"]
    assert validate_corpus(dup_corpus, dup_report)["valid"] is False

    few_zh, few_zh_report = _make_valid_corpus_and_report(n_en=30, n_zh=5)
    assert validate_corpus(few_zh, few_zh_report)["valid"] is False

    dl_corpus, dl_report = _make_valid_corpus_and_report()
    dl_corpus[0]["text"] += '\n[x](#x "Direct link to x")'
    dl_corpus[0]["char_count"] = len(dl_corpus[0]["text"])
    assert validate_corpus(dl_corpus, dl_report)["valid"] is False

    bad_fffd, bad_fffd_report = _make_valid_corpus_and_report()
    bad_fffd[0]["text"] += "\ufffd" * 500
    bad_fffd[0]["char_count"] = len(bad_fffd[0]["text"])
    assert validate_corpus(bad_fffd, bad_fffd_report)["valid"] is False

    flat_corpus, flat_report = _make_valid_corpus_and_report()
    flat_corpus[0]["text"] = "## Only One\n" + ("word " * 700)
    flat_corpus[0]["char_count"] = len(flat_corpus[0]["text"])
    assert validate_corpus(flat_corpus, flat_report)["valid"] is False

    high_red_corpus, high_red_report = _make_valid_corpus_and_report()
    high_red_report["docs"][0]["reduction_pct"] = 40.0
    assert validate_corpus(high_red_corpus, high_red_report)["valid"] is False

    small_total, small_report = _make_valid_corpus_and_report()
    for d in small_total:
        d["text"] = d["text"][:3200]
        d["char_count"] = len(d["text"])
    assert validate_corpus(small_total, small_report)["valid"] is False


def test_html_to_markdown_extracts_article_and_strips_noise() -> None:
    from rb.corpus.clean import count_top_level_sections
    from rb.corpus.html_md import html_to_markdown

    html = (
        "<html><head><title>Sample Guide</title><script>var x=1;</script></head>"
        "<body><nav><a href='/'>Home</a></nav>"
        "<article>"
        "<h1>Sample Guide¶</h1>"
        "<h2>First Section<a href='#first'>¶</a></h2>"
        "<p>Use <code>rb verify</code> to validate corpus criteria.</p>"
        "<pre><code>def hello():\n    return 1\n</code></pre>"
        "<h2>Second Section #</h2>"
        "<p>Details inside the second section.</p>"
        "</article>"
        "<aside>Sidebar noise</aside></body></html>"
    )
    title, md = html_to_markdown(html, "fallback")
    assert title == "Sample Guide"
    assert "Home" not in md and "Sidebar noise" not in md and "var x=1" not in md
    assert "¶" not in md
    assert "# Sample Guide" in md
    assert "## First Section" in md and "## Second Section" in md
    assert "`rb verify`" in md
    assert "```\ndef hello():\n    return 1\n```" in md
    assert count_top_level_sections(md) == 2


def test_fetch_sources_fallback_and_circuit_breaker(tmp_path: Path, monkeypatch) -> None:
    from rb.config import RetryConfig
    from rb.corpus import fetch as fetch_mod
    from rb.errors import ConnectionResetAPIError

    sources = tmp_path / "sources.txt"
    sources.write_text(
        "https://example.com/a\nhttps://example.com/b\nhttps://example.com/c\n",
        encoding="utf-8",
    )
    seen_urls: list[str] = []

    def fake_get(url: str, timeout_s: float, retry_cfg: object) -> str:
        seen_urls.append(url)
        if url.startswith("https://r.jina.ai/"):
            raise ConnectionResetAPIError("EOF")
        return (
            "<html><head><title>Doc</title></head><body><main>"
            "<h2>One</h2><p>Paragraph one.</p>"
            "<h2>Two</h2><p>Paragraph two.</p>"
            "</main></body></html>"
        )

    monkeypatch.setattr(fetch_mod, "get_text", fake_get)
    docs = fetch_mod.fetch_sources(
        sources, tmp_path / "raw", tmp_path / "corpus.json", 10.0, RetryConfig(1, [0.0], [429])
    )
    assert len(docs) == 3
    assert seen_urls == [
        "https://r.jina.ai/https://example.com/a",
        "https://example.com/a",
        "https://r.jina.ai/https://example.com/b",
        "https://example.com/b",
        "https://example.com/c",
    ]


def test_validate_chunks_passes_and_catches_failures() -> None:
    from rb.corpus.validate import validate_chunks

    sample_text = " ".join(f"word{i}" for i in range(25))
    valid_by_budget = {
        256: [
            {
                "chunk_id": "d1#0000",
                "doc_id": "d1",
                "title_path": "H1",
                "n_tokens": count_tokens(sample_text),
                "text": sample_text,
            }
        ],
        512: [
            {
                "chunk_id": "d1#0000",
                "doc_id": "d1",
                "title_path": "H1",
                "n_tokens": count_tokens(sample_text),
                "text": sample_text,
            }
        ],
    }
    assert validate_chunks(valid_by_budget, min_counts={256: 1, 512: 1})["valid"] is True

    over = {256: [{**valid_by_budget[256][0], "n_tokens": 300}]}
    assert validate_chunks(over, min_counts={256: 1})["valid"] is False

    short_txt = "too short"
    under_item = {
        **valid_by_budget[256][0],
        "n_tokens": count_tokens(short_txt),
        "text": short_txt,
    }
    assert validate_chunks({256: [under_item]}, min_counts={256: 1})["valid"] is False

    dup = {
        256: [
            valid_by_budget[256][0],
            {**valid_by_budget[256][0], "chunk_id": "d1#0001"},
        ]
    }
    assert validate_chunks(dup, min_counts={256: 1})["valid"] is False

    low_tp = {256: [{**valid_by_budget[256][0], "title_path": ""}]}
    assert validate_chunks(low_tp, min_counts={256: 1})["valid"] is False

    bad_seq = {256: [{**valid_by_budget[256][0], "chunk_id": "d1#0002"}]}
    assert validate_chunks(bad_seq, min_counts={256: 1})["valid"] is False

    assert validate_chunks(valid_by_budget, min_counts={256: 5, 512: 1})["valid"] is False


def test_validate_queries_strict_manual() -> None:
    cats = ["concept", "api_usage", "configuration", "troubleshooting", "multi_hop"]
    g1 = "Chunking splits long documents into searchable pieces for retrieval."
    g2 = "Hybrid fusion combines sparse and dense retrieval scores reliably."
    doc_text = f"# Guide\n{g1} {g2}"
    corpus = [{"doc_id": "g", "text": doc_text}]
    chunks = {256: [{"chunk_id": "g#0000", "text": doc_text}]}

    rows = []
    for i in range(50):
        cat = cats[i // 10]
        rows.append(
            {
                "qid": f"q{i+1:02d}",
                "query": f"Question {i} about system behavior?",
                "lang": "en" if i < 25 else "zh",
                "category": cat,
                "style": "terminology" if i % 2 == 0 else "colloquial",
                "gold": [g1, g2] if cat == "multi_hop" else [g1],
            }
        )
    ok = validate_queries(rows, corpus, chunks, strict_manual=True)
    assert ok["valid"] is True
    assert ok["distributions"]["style"] == {"terminology": 25, "colloquial": 25}

    assert validate_queries(rows[:49], corpus, chunks, strict_manual=True)["valid"] is False

    bad_cat = [dict(r) for r in rows]
    bad_cat[0]["category"] = "api_usage"
    assert validate_queries(bad_cat, corpus, chunks, strict_manual=True)["valid"] is False

    bad_style = [dict(r) for r in rows]
    bad_style[0]["style"] = "colloquial"
    assert validate_queries(bad_style, corpus, chunks, strict_manual=True)["valid"] is False

    bad_mh = [dict(r) for r in rows]
    bad_mh[40]["gold"] = [g1]
    assert validate_queries(bad_mh, corpus, chunks, strict_manual=True)["valid"] is False

    too_many = [dict(r) for r in rows]
    too_many[0]["gold"] = [g1, g2, g1, g2]
    assert validate_queries(too_many, corpus, chunks, strict_manual=True)["valid"] is False

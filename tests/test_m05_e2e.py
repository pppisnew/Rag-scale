"""End-to-end M0.5 offline benchmark smoke test verifying determinism and SVG output."""

import json
from pathlib import Path

import pytest

from adapters.cli.main import main as cli_main
from rb.corpus.chunk import build_chunks
from rb.corpus.fetch import atomic_write_text


def _setup_mini_repo(root: Path) -> Path:
    default_cfg = Path(__file__).resolve().parent.parent / "configs/default.json"
    cfg = json.loads(default_cfg.read_text(encoding="utf-8"))
    cfg["chunk"]["budgets"] = [256, 512]
    cfg["experiments"]["e1"]["budgets"] = [256, 512]
    cfg["experiments"]["e2"]["pools"] = [10, 20]
    cfg["bootstrap"]["n_resamples"] = 200
    cfg_path = root / "configs/mini.json"
    atomic_write_text(cfg_path, json.dumps(cfg, indent=2))

    pricing = {
        "currency": "CNY",
        "unit": "per_1m_tokens",
        "fetched_date": "2026-12-02",
        "models": {
            "BAAI/bge-m3": {"provider": "SiliconFlow", "input_price": 0.07},
            "BAAI/bge-reranker-v2-m3": {"provider": "SiliconFlow", "input_price": 0.07},
        },
    }
    atomic_write_text(root / "configs/pricing.json", json.dumps(pricing))

    docs = [
        {
            "doc_id": "alpha",
            "title": "Alpha",
            "url": "https://example.com/alpha",
            "lang": "en",
            "char_count": 300,
            "fetched_at": "2026-12-02T12:00:00+08:00",
            "text": (
                "# Alpha\n"
                "BM25 matches exact identifiers and error codes reliably across technical docs. "
                + ("Extra context about sparse indexing and token frequencies. " * 4)
            ),
        },
        {
            "doc_id": "beta",
            "title": "Beta",
            "url": "https://example.com/beta",
            "lang": "zh",
            "char_count": 300,
            "fetched_at": "2026-12-02T12:00:00+08:00",
            "text": (
                "# Beta\n"
                "语义检索能够理解同义改写和口语化提问，从而提升召回覆盖率。"
                + ("补充说明向量归一化与余弦相似度的具体计算过程。" * 4)
            ),
        },
    ]
    corpus_path = root / "data/corpus.json"
    atomic_write_text(corpus_path, json.dumps(docs, ensure_ascii=False))
    for b in (256, 512):
        build_chunks(corpus_path, root / f"data/chunks_{b}.json", b, 0.125, 20)

    queries = [
        {
            "qid": "q1",
            "query": "Which strategy handles exact error codes well?",
            "lang": "en",
            "category": "concept",
            "style": "terminology",
            "gold": ["BM25 matches exact identifiers and error codes reliably"],
        },
        {
            "qid": "q2",
            "query": "为什么大白话提问也能匹配到相关段落？",
            "lang": "zh",
            "category": "concept",
            "style": "colloquial",
            "gold": ["语义检索能够理解同义改写和口语化提问"],
        },
    ]
    atomic_write_text(
        root / "data/queries_manual.jsonl",
        "\n".join(json.dumps(q, ensure_ascii=False) for q in queries) + "\n",
    )
    return cfg_path


def test_offline_e2e_determinism_and_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    cfg_path = _setup_mini_repo(tmp_path)
    dotenv_missing = tmp_path / "missing.env"

    rc1 = cli_main(
        [
            "run",
            "--config",
            str(cfg_path),
            "--pricing",
            str(tmp_path / "configs/pricing.json"),
            "--root",
            str(tmp_path),
            "--dotenv",
            str(dotenv_missing),
            "--json",
        ]
    )
    assert rc1 == 0
    env1 = json.loads(capsys.readouterr().out)
    assert env1["code"] == "OK_OFFLINE_FALLBACK"
    m1_csv = (tmp_path / "out/metrics_e1.csv").read_text(encoding="utf-8")

    rc2 = cli_main(
        [
            "run",
            "--config",
            str(cfg_path),
            "--pricing",
            str(tmp_path / "configs/pricing.json"),
            "--root",
            str(tmp_path),
            "--dotenv",
            str(dotenv_missing),
            "--json",
        ]
    )
    assert rc2 == 0
    _ = capsys.readouterr()
    m2_csv = (tmp_path / "out/metrics_e1.csv").read_text(encoding="utf-8")

    report_lines = (tmp_path / "docs/report.md").read_text(encoding="utf-8").splitlines()
    assert any("离线占位模式" in line for line in report_lines[:5])
    assert "N/A" in m1_csv
    svg_text = (tmp_path / "out/figures/quality_latency_cost.svg").read_text(encoding="utf-8")
    assert svg_text.startswith("<svg ")

    # Ignore latency columns (10..15) when asserting 6-decimal deterministic metric equality
    rows1 = [line.split(",")[:9] for line in m1_csv.splitlines()]
    rows2 = [line.split(",")[:9] for line in m2_csv.splitlines()]
    assert rows1 == rows2


def test_latency_cache_roundtrip(tmp_path: Path) -> None:
    from rb.clients.cache import CacheStore, make_embed_latency_key, make_rerank_latency_key

    store = CacheStore(tmp_path)
    ek = make_embed_latency_key("BAAI/bge-m3", "  Query  One ")
    assert store.get_latency(ek) is None
    store.put_latency(ek, "embed_query", "BAAI/bge-m3", 123.45)
    assert pytest.approx(123.45, abs=1e-6) == store.get_latency(ek)

    rk = make_rerank_latency_key("BAAI/bge-reranker-v2-m3", "q", ["a#0000", "b#0001"])
    store.put_latency(rk, "rerank_pool", "BAAI/bge-reranker-v2-m3", 456.78)
    assert pytest.approx(456.78, abs=1e-6) == store.get_latency(rk)


def test_warm_rerun_makes_zero_network_calls_and_preserves_real_e2e_ms(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import csv
    import time

    from rb.clients import siliconflow as sf_mod

    cfg_path = _setup_mini_repo(tmp_path)
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-mock-live")
    monkeypatch.setenv("RB_CACHE_DIR", str(tmp_path / "cache"))
    calls = {"embed": 0, "rerank": 0}

    def fake_post(
        url: str, payload: dict, headers: dict, timeout_s: float, retry_cfg: object
    ) -> dict:
        time.sleep(0.005)
        if url.endswith("/embeddings"):
            calls["embed"] += 1
            inputs = payload["input"]
            data = [
                {"index": i, "embedding": sf_mod.placeholder_embedding("mock", txt).tolist()}
                for i, txt in enumerate(inputs)
            ]
            return {"data": data, "usage": {"total_tokens": len(inputs) * 8}}
        calls["rerank"] += 1
        docs = payload["documents"]
        return {
            "results": [{"index": i, "relevance_score": 0.9 - i * 0.05} for i in range(len(docs))],
            "meta": {"tokens": {"input_tokens": 12}},
        }

    monkeypatch.setattr(sf_mod, "post_json", fake_post)
    base_args = [
        "run", "--config", str(cfg_path), "--pricing", str(tmp_path / "configs/pricing.json"),
        "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
    ]

    assert cli_main(base_args) == 0
    _ = capsys.readouterr()
    assert calls["embed"] > 0 and calls["rerank"] > 0
    rows1 = list(csv.DictReader((tmp_path / "out/metrics_e1.csv").open(encoding="utf-8")))
    s1_e2e_1 = float(next(r["e2e_p50_ms"] for r in rows1 if r["strategy"] == "S1"))
    s3_e2e_1 = float(next(r["e2e_p50_ms"] for r in rows1 if r["strategy"] == "S3"))
    assert s1_e2e_1 >= 4.0 and s3_e2e_1 >= 4.0

    calls["embed"] = 0
    calls["rerank"] = 0
    assert cli_main(base_args) == 0
    _ = capsys.readouterr()
    assert calls["embed"] == 0 and calls["rerank"] == 0
    rows2 = list(csv.DictReader((tmp_path / "out/metrics_e1.csv").open(encoding="utf-8")))
    assert [r["ndcg"] for r in rows1] == [r["ndcg"] for r in rows2]
    assert float(next(r["e2e_p50_ms"] for r in rows2 if r["strategy"] == "S1")) == pytest.approx(
        s1_e2e_1, abs=1.0
    )
    assert float(next(r["e2e_p50_ms"] for r in rows2 if r["strategy"] == "S3")) == pytest.approx(
        s3_e2e_1, abs=1.0
    )

    calls["embed"] = 0
    calls["rerank"] = 0
    assert cli_main([*base_args, "--fresh-latency"]) == 0
    _ = capsys.readouterr()
    assert calls["embed"] > 0 and calls["rerank"] > 0

"""Unit tests for FR-E1 (7 metric cases), FR-E2 percentile, and FR-E3 bootstrap."""

import math
from pathlib import Path

import pytest

from rb.errors import ValidationError
from rb.eval.cost import compute_cost_row
from rb.eval.latency import percentile
from rb.eval.metrics import score_query
from rb.eval.stats import paired_bootstrap
from rb.report.markdown import render_report
from rb.retrieve.types import Hit


def test_metrics_case_a_rank_one_full_score() -> None:
    hits = [Hit("c1", 1.0, 1)]
    cmap = {"c1": "exact answer snippet here"}
    res = score_query(hits, cmap, ["exact answer snippet here"], k=10)
    assert res == {"recall": 1.0, "mrr": 1.0, "ndcg": 1.0}


def test_metrics_case_b_two_golds_one_hit() -> None:
    hits = [Hit("c1", 1.0, 1), Hit("c2", 0.5, 2)]
    cmap = {"c1": "unrelated", "c2": "first gold piece"}
    res = score_query(hits, cmap, ["first gold piece", "second gold piece"], k=10)
    assert pytest.approx(0.5, abs=1e-9) == res["recall"]
    assert pytest.approx(0.5, abs=1e-9) == res["mrr"]
    idcg = 1.0 / math.log2(2) + 1.0 / math.log2(3)
    dcg = 1.0 / math.log2(3)
    assert pytest.approx(dcg / idcg, abs=1e-9) == res["ndcg"]


def test_metrics_case_c_k_truncation_denominator() -> None:
    hits = [Hit(f"c{i}", 1.0 / i, i) for i in range(1, 7)]
    cmap = {f"c{i}": f"gold_{i}" for i in range(1, 7)}
    golds = [f"gold_{i}" for i in range(1, 8)]
    res = score_query(hits, cmap, golds, k=5)
    assert pytest.approx(1.0, abs=1e-9) == res["recall"]


def test_metrics_case_d_zero_when_all_missed() -> None:
    hits = [Hit("c1", 1.0, 1)]
    res = score_query(hits, {"c1": "nothing matches"}, ["target gold text"], k=10)
    assert res == {"recall": 0.0, "mrr": 0.0, "ndcg": 0.0}


def test_metrics_case_e_fewer_hits_than_k_safe() -> None:
    hits = [Hit("c1", 1.0, 1)]
    res = score_query(hits, {"c1": "only hit"}, ["only hit"], k=10)
    assert res == {"recall": 1.0, "mrr": 1.0, "ndcg": 1.0}


def test_metrics_case_f_idcg_uses_min_gold_k() -> None:
    hits = [Hit("c1", 1.0, 1)]
    cmap = {"c1": "single gold"}
    res = score_query(hits, cmap, ["single gold"], k=10)
    assert pytest.approx(1.0, abs=1e-9) == res["ndcg"]


def test_metrics_case_g_overlap_duplicate_gold_deduplicated() -> None:
    hits = [Hit("c1", 1.0, 1), Hit("c2", 0.9, 2)]
    cmap = {"c1": "overlap gold one", "c2": "overlap gold one continues"}
    res = score_query(hits, cmap, ["gold one", "gold two"], k=10)
    assert pytest.approx(0.5, abs=1e-9) == res["recall"]
    idcg = 1.0 / math.log2(2) + 1.0 / math.log2(3)
    dcg = 1.0 / math.log2(2)
    assert pytest.approx(dcg / idcg, abs=1e-9) == res["ndcg"]


def test_percentile_linear_interpolation() -> None:
    assert percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0
    assert pytest.approx(38.5, abs=1e-9) == percentile([10.0, 20.0, 30.0, 40.0], 95.0)


def test_bootstrap_reproducible_length_check_and_four_verdicts() -> None:
    with pytest.raises(ValidationError):
        paired_bootstrap([0.5], [0.5, 0.6])

    a = [0.8, 0.7, 0.9, 0.6, 0.85, 0.75, 0.88, 0.92]
    b = [0.4, 0.3, 0.5, 0.2, 0.45, 0.35, 0.48, 0.52]
    r1 = paired_bootstrap(a, b, seed=42)
    r2 = paired_bootstrap(a, b, seed=42)
    assert r1 == r2
    assert r1.verdict == "significant"

    r_small = paired_bootstrap([0.52] * 10, [0.50] * 10, seed=42, equivalence_threshold=0.03)
    assert r_small.verdict == "small_effect"

    r_eq = paired_bootstrap(
        [0.50, 0.51, 0.49, 0.52, 0.48, 0.50],
        [0.50, 0.49, 0.51, 0.50, 0.50, 0.50],
        seed=42,
        equivalence_threshold=0.03,
    )
    assert r_eq.verdict == "equivalent"

    r_inc = paired_bootstrap(
        [0.9, 0.1, 0.8, 0.2, 0.7, 0.3],
        [0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
        seed=42,
    )
    assert r_inc.verdict in {"inconclusive", "equivalent"}


def test_compute_cost_row_normalizes_by_n_queries() -> None:
    s0 = compute_cost_row(
        strategy="S0", chunk_budget=512, query_tokens=0, candidate_tokens=0,
        embed_price_per_1m=0.07, rerank_price_per_1m=0.07,
        paid_query_tokens=0, paid_candidate_tokens=0, n_queries=50,
    )
    assert s0["theory_cost_per_1k"] == 0.0
    s3 = compute_cost_row(
        strategy="S3", chunk_budget=512, query_tokens=1671, candidate_tokens=203622,
        embed_price_per_1m=0.07, rerank_price_per_1m=0.07,
        paid_query_tokens=0, paid_candidate_tokens=0, n_queries=50,
    )
    assert s3["theory_cost_per_1k"] == 0.2874
    assert s3["paid_cost_per_1k"] == 0.0
    s3_single = compute_cost_row(
        strategy="S3", chunk_budget=512, query_tokens=1671, candidate_tokens=203622,
        embed_price_per_1m=0.07, rerank_price_per_1m=0.07,
        paid_query_tokens=0, paid_candidate_tokens=0,
    )
    assert s3_single["theory_cost_per_1k"] == 14.3705


def test_render_report_includes_e5_stats_and_conclusions(tmp_path: Path) -> None:
    artifacts = {
        "manifest": {
            "offline_mode": False, "corpus_sha256_8": "aaa11111",
            "queries_manual_sha256_8": "bbb22222", "config_sha256_8": "ccc33333",
            "segmenter": "jieba", "tokenizer": "tiktoken:cl100k_base",
            "os": "macOS", "cpu": "arm64",
            "models": {"embed": "BAAI/bge-m3", "rerank": "BAAI/bge-reranker-v2-m3"},
        },
        "metrics_e1": [
            {
                "experiment_id": "E1-512-S1-k10", "strategy": "S1", "chunk_budget": 512,
                "k": 10, "n": 50, "recall": "0.820000", "mrr": "0.596103",
                "ndcg": "0.611985", "index_p50_ms": "0.165", "e2e_p95_ms": "661.167",
                "theory_cost_per_1k": "0.0023",
            },
            {
                "experiment_id": "E1-512-S2-k10", "strategy": "S2", "chunk_budget": 512,
                "k": 10, "n": 50, "recall": "0.830000", "mrr": "0.577714",
                "ndcg": "0.593355", "index_p50_ms": "0.691", "e2e_p95_ms": "661.774",
                "theory_cost_per_1k": "0.0023",
            },
            {
                "experiment_id": "E1-512-S3-k10", "strategy": "S3", "chunk_budget": 512,
                "k": 10, "n": 50, "recall": "0.870000", "mrr": "0.697024",
                "ndcg": "0.699403", "index_p50_ms": "2.595", "e2e_p95_ms": "1316.586",
                "theory_cost_per_1k": "0.2874",
            },
        ],
        "stats_e1": [
            {
                "experiment_id": f"E1-{b}", "strategy_a": "S2", "strategy_b": "S1",
                "mean_diff": d, "ci_low": "-0.05", "ci_high": "0.05",
                "p_value": "0.700000", "n": 50, "verdict": "equivalent",
            }
            for b, d in ((256, "0.000500"), (512, "-0.018600"), (1024, "0.011700"))
        ] + [
            {
                "experiment_id": "E1-512", "strategy_a": "S3", "strategy_b": "S2",
                "mean_diff": "0.106049", "ci_low": "0.041869", "ci_high": "0.173686",
                "p_value": "0.001000", "n": 50, "verdict": "significant",
            }
        ],
        "metrics_e2": [
            {
                "experiment_id": "E2-512-P10", "rerank_pool": 10, "chunk_budget": 512,
                "ndcg@10": "0.682637", "e2e_p95_ms": "1036.490",
                "theory_cost_per_1k": "0.1506", "n": 50,
            },
            {
                "experiment_id": "E2-512-P50", "rerank_pool": 50, "chunk_budget": 512,
                "ndcg@10": "0.706921", "e2e_p95_ms": "2394.104",
                "theory_cost_per_1k": "0.6800", "n": 50,
            },
            {
                "experiment_id": "E2-512-P100", "rerank_pool": 100, "chunk_budget": 512,
                "ndcg@10": "0.702139", "e2e_p95_ms": "3851.734",
                "theory_cost_per_1k": "1.3180", "n": 50,
            },
        ],
        "slices": [
            {
                "slice": "style:terminology", "strategy": s,
                "chunk_budget": 512, "ndcg@10": v, "n": 25,
            }
            for s, v in (("S0", "0.69"), ("S1", "0.71"), ("S2", "0.72"), ("S3", "0.81"))
        ] + [
            {"slice": "style:colloquial", "strategy": s, "chunk_budget": 512, "ndcg@10": v, "n": 25}
            for s, v in (("S0", "0.37"), ("S1", "0.50"), ("S2", "0.45"), ("S3", "0.58"))
        ],
        "metrics_e5": [
            {
                "experiment_id": "E5-512-S2-k10", "strategy": "S2", "chunk_budget": 512,
                "k": 10, "n": 113, "recall": "0.938053", "ndcg": "0.787656",
            }
        ],
        "stats_e5": [
            {
                "experiment_id": "E5-512", "strategy_a": "S2", "strategy_b": "S1",
                "mean_diff": "0.086413", "ci_low": "0.050871", "ci_high": "0.122802",
                "p_value": "0.000000", "n": 113, "verdict": "significant",
            }
        ],
    }
    overview = {
        "doc_count": 35, "char_count": 359163,
        "chunk_counts": {"256": 750, "512": 563, "1024": 521},
        "manual_query_count": 50, "synthetic_query_count": 113,
    }
    text = render_report(
        artifacts, overview=overview, svg_rel_path="../out/figures/quality_latency_cost.svg",
        out_path=tmp_path / "report.md",
    )
    assert "| 分块数 (256 / 512 / 1024) | 750 / 563 / 521 |" in text
    assert "### 6.1 E5 配对显著性检验" in text
    assert "## 7. 核心结论与假设检验" in text
    assert "**H1（分块 × 策略交互）— 证伪**" in text
    assert "**H2（重排收益递减与拐点）— 成立**" in text
    assert "**H3（语料风格依赖）— 成立**" in text

    artifacts["manifest"]["offline_mode"] = True
    off_text = render_report(
        artifacts, overview=overview, svg_rel_path="../out/figures/quality_latency_cost.svg",
        out_path=tmp_path / "report_off.md",
    )
    assert "离线占位模式下不输出假设验证结论" in off_text

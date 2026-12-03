"""Unit tests for FR-E1 (7 metric cases), FR-E2 percentile, and FR-E3 bootstrap."""

import math

import pytest

from rb.errors import ValidationError
from rb.eval.latency import percentile
from rb.eval.metrics import score_query
from rb.eval.stats import paired_bootstrap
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

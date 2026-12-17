"""Experiment runner executing E1, E2, E4, E5, cost accounting, and manifest generation."""

import csv
import hashlib
import json
import os
import platform
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from rb.clients.cache import (
    CacheStore,
    make_embed_key,
    make_embed_latency_key,
    make_rerank_latency_key,
)
from rb.clients.siliconflow import SiliconFlowClient
from rb.config import AppConfig, EnvSettings, ExperimentsConfig
from rb.corpus.chunk import active_tokenizer_name
from rb.corpus.fetch import atomic_write_text
from rb.corpus.validate import load_queries_jsonl
from rb.errors import ConfigError, ValidationError
from rb.eval.cost import compute_cost_row, load_pricing
from rb.eval.latency import measure_serial_ms, summarize_latencies
from rb.eval.metrics import evaluate_query_rows, find_matched_golds
from rb.eval.stats import paired_bootstrap
from rb.index.bm25 import BM25Index, active_segmenter_name
from rb.index.dense import DenseIndex
from rb.retrieve.strategies import (
    StrategyOutput,
    run_s0,
    run_s1_from_vector,
    run_s2_from_hits,
    run_s3_from_pool,
)
from rb.retrieve.types import Hit

_METRIC_COLS = [
    "experiment_id", "strategy", "chunk_budget", "k", "recall", "precision_not_used",
    "mrr", "ndcg", "n", "index_p50_ms", "index_p95_ms", "index_p99_ms",
    "e2e_p50_ms", "e2e_p95_ms", "e2e_p99_ms", "theory_cost_per_1k",
]
_STAT_COLS = [
    "experiment_id", "strategy_a", "strategy_b", "metric", "k",
    "mean_diff", "ci_low", "ci_high", "p_value", "n", "verdict",
]


@dataclass(frozen=True)
class BudgetContext:
    """Prepared indices and chunk map for one chunk_budget."""

    budget: int
    chunks: list[dict[str, Any]]
    text_map: dict[str, str]
    bm25: BM25Index
    dense: DenseIndex


def _sha256_prefix(path: Path, length: int = 8) -> str:
    if not path.is_file():
        return "missing"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:length]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def _format_num(val: float | None, digits: int = 6) -> str:
    return "N/A" if val is None else f"{val:.{digits}f}"


def _build_metric_row(
    *,
    exp_id: str,
    strategy: str,
    budget: int,
    k: int,
    per_query_scores: list[dict[str, Any]] | None,
    idx_ms: list[float] | None,
    e2e_ms: list[float] | None,
    theory_cost: float | None,
    n_queries: int,
) -> dict[str, Any]:
    if per_query_scores is None or idx_ms is None or e2e_ms is None:
        na_vals = {col: "N/A" for col in _METRIC_COLS[4:]}
        return {
            "experiment_id": exp_id, "strategy": strategy, "chunk_budget": budget, "k": k,
            **na_vals, "precision_not_used": "", "n": n_queries,
        }
    n = len(per_query_scores)
    idx_sum, e2e_sum = summarize_latencies(idx_ms), summarize_latencies(e2e_ms)
    return {
        "experiment_id": exp_id, "strategy": strategy, "chunk_budget": budget, "k": k,
        "recall": _format_num(sum(r[f"recall@{k}"] for r in per_query_scores) / n, 6),
        "precision_not_used": "",
        "mrr": _format_num(sum(r[f"mrr@{k}"] for r in per_query_scores) / n, 6),
        "ndcg": _format_num(sum(r[f"ndcg@{k}"] for r in per_query_scores) / n, 6),
        "n": n,
        "index_p50_ms": _format_num(idx_sum["p50_ms"], 3),
        "index_p95_ms": _format_num(idx_sum["p95_ms"], 3),
        "index_p99_ms": _format_num(idx_sum["p99_ms"], 3),
        "e2e_p50_ms": _format_num(e2e_sum["p50_ms"], 3),
        "e2e_p95_ms": _format_num(e2e_sum["p95_ms"], 3),
        "e2e_p99_ms": _format_num(e2e_sum["p99_ms"], 3),
        "theory_cost_per_1k": _format_num(theory_cost, 4),
    }


def _measure_query_embed_e2e(
    q_texts: list[str],
    client: SiliconFlowClient,
    cache: CacheStore | None,
    cfg: AppConfig,
    allow_placeholder: bool,
    fresh_latency: bool,
) -> tuple[list[float], int]:
    e2e_ms: list[float] = []
    q_toks = 0
    use_cache = (not fresh_latency) and (not allow_placeholder) and (cache is not None)
    for q in q_texts:
        ekey = make_embed_key(cfg.models.embed, q)
        lkey = make_embed_latency_key(cfg.models.embed, q)
        if use_cache:
            assert cache is not None
            c_vec = cache.get_embedding(ekey)
            c_ms = cache.get_latency(lkey)
            if c_vec is not None and c_ms is not None:
                e2e_ms.append(c_ms)
                q_toks += c_vec[1]
                continue
        t0 = time.perf_counter()
        res = client.embed([q], bypass_cache=True)
        elapsed = (time.perf_counter() - t0) * 1000.0
        if res.is_placeholder and not allow_placeholder:
            raise ValidationError(
                "Placeholder query embedding forbidden when API key is configured",
                code="ERR_PLACEHOLDER_FORBIDDEN",
            )
        e2e_ms.append(elapsed)
        q_toks += res.token_counts[0] if res.token_counts else 0
        if cache is not None and not allow_placeholder:
            cache.put_latency(lkey, "embed_query", cfg.models.embed, elapsed)
    return e2e_ms, q_toks


def _evaluate_s0_to_s2(
    ctx: BudgetContext,
    queries: list[dict[str, Any]],
    q_texts: list[str],
    q_embed_e2e_ms: list[float],
    q_toks: int,
    client: SiliconFlowClient,
    cfg: AppConfig,
) -> tuple[dict[str, dict[str, Any]], list[list[Hit]]]:
    recall_k = cfg.strategies.recall_k
    prewarm = client.embed(q_texts, bypass_cache=False)
    q_vecs = [prewarm.vectors[i] for i in range(len(queries))]

    s0_out, s0_ms = measure_serial_ms(q_texts, lambda q: run_s0(ctx.bm25, q, recall_k))
    s1_out, s1_ms = measure_serial_ms(
        q_vecs, lambda v: run_s1_from_vector(ctx.dense, v, recall_k)
    )
    s2_out, s2_fuse = measure_serial_ms(
        list(zip(s0_out, s1_out, strict=True)),
        lambda p: run_s2_from_hits(
            p[0].hits, p[1].hits, rrf_k=cfg.strategies.rrf_k, top_k=recall_k
        ),
    )
    s1_e2e = [q_ms + idx_ms for q_ms, idx_ms in zip(q_embed_e2e_ms, s1_ms, strict=True)]
    s2_idx = [a + b + c for a, b, c in zip(s0_ms, s1_ms, s2_fuse, strict=True)]
    s2_e2e = [q_ms + idx for q_ms, idx in zip(q_embed_e2e_ms, s2_idx, strict=True)]
    results = {
        "S0": {"outputs": s0_out, "idx_ms": s0_ms, "e2e_ms": s0_ms, "q_toks": 0},
        "S1": {"outputs": s1_out, "idx_ms": s1_ms, "e2e_ms": s1_e2e, "q_toks": q_toks},
        "S2": {"outputs": s2_out, "idx_ms": s2_idx, "e2e_ms": s2_e2e, "q_toks": q_toks},
    }
    return results, [out.hits for out in s2_out]


def _measure_rerank_e2e(
    items: list[tuple[dict[str, Any], list[Hit]]],
    ctx: BudgetContext,
    client: SiliconFlowClient,
    cache: CacheStore | None,
    rerank_model: str,
    rerank_pool: int,
    top_k: int,
    allow_placeholder: bool,
    degrade_on_error: bool,
    fresh_latency: bool,
) -> tuple[list[StrategyOutput], list[float]]:
    outs: list[StrategyOutput] = []
    timings_ms: list[float] = []
    use_cache = (not fresh_latency) and (not allow_placeholder) and (cache is not None)
    for q_obj, pool_hits in items:
        query = str(q_obj["query"])
        cids = [h.chunk_id for h in pool_hits[:rerank_pool]]
        lkey = make_rerank_latency_key(rerank_model, query, cids)
        if use_cache:
            assert cache is not None
            c_ms = cache.get_latency(lkey)
            if c_ms is not None:
                res = run_s3_from_pool(
                    query, pool_hits, ctx.text_map, client,
                    rerank_pool=rerank_pool, top_k=top_k, bypass_cache=False,
                    degrade_on_error=degrade_on_error,
                )
                if res.available and res.cache_hits == len(cids):
                    outs.append(res)
                    timings_ms.append(c_ms)
                    continue
        t0 = time.perf_counter()
        res = run_s3_from_pool(
            query, pool_hits, ctx.text_map, client,
            rerank_pool=rerank_pool, top_k=top_k, bypass_cache=True,
            degrade_on_error=degrade_on_error,
        )
        elapsed = (time.perf_counter() - t0) * 1000.0
        if res.available and cache is not None and not allow_placeholder:
            cache.put_latency(lkey, "rerank_pool", rerank_model, elapsed)
        outs.append(res)
        timings_ms.append(elapsed)
    return outs, timings_ms


def _evaluate_s3_pool(
    ctx: BudgetContext,
    queries: list[dict[str, Any]],
    s2_pools: list[list[Hit]],
    s2_idx_ms: list[float],
    s2_e2e_ms: list[float],
    client: SiliconFlowClient,
    cache: CacheStore | None,
    rerank_model: str,
    rerank_pool: int,
    top_k: int,
    allow_placeholder: bool,
    degrade_on_error: bool,
    fresh_latency: bool,
) -> dict[str, Any]:
    items = list(zip(queries, s2_pools, strict=True))
    e2e_outs, rr_e2e = _measure_rerank_e2e(
        items, ctx, client, cache, rerank_model, rerank_pool, top_k,
        allow_placeholder, degrade_on_error, fresh_latency,
    )
    if any(not out.available for out in e2e_outs):
        reasons = [out.degraded_reason for out in e2e_outs if out.degraded_reason]
        return {
            "available": False, "outputs": e2e_outs, "idx_ms": None, "e2e_ms": None,
            "q_toks": 0, "c_toks": 0, "degraded_reason": reasons[0] if reasons else "unavailable",
        }
    idx_outs, rr_idx = measure_serial_ms(
        items,
        lambda item: run_s3_from_pool(
            str(item[0]["query"]), item[1], ctx.text_map, client,
            rerank_pool=rerank_pool, top_k=top_k, bypass_cache=False,
            degrade_on_error=degrade_on_error,
        ),
    )
    return {
        "available": True, "outputs": idx_outs,
        "idx_ms": [a + b for a, b in zip(s2_idx_ms, rr_idx, strict=True)],
        "e2e_ms": [a + b for a, b in zip(s2_e2e_ms, rr_e2e, strict=True)],
        "q_toks": sum(out.query_tokens for out in e2e_outs),
        "c_toks": sum(out.candidate_tokens for out in e2e_outs),
        "degraded_reason": None,
    }


def _score_strategy_queries(
    strat: str, outputs: list[StrategyOutput], queries: list[dict[str, Any]],
    text_map: dict[str, str], ks: tuple[int, ...], budget: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q, out in zip(queries, outputs, strict=True):
        scores = evaluate_query_rows(out.hits, text_map, q["gold"], ks=ks)
        rows.append(
            {
                "qid": q["qid"], "strategy": strat, "chunk_budget": budget,
                "category": q.get("category", "unknown"),
                "lang": q.get("lang", "unknown"),
                "style": q.get("style", "unknown"),
                **{k_name: round(val, 6) for k_name, val in scores.items()},
            }
        )
    return rows


def _compute_stats_rows(
    exp_prefix: str, budget: int, per_strat: dict[str, list[dict[str, Any]]], cfg: AppConfig
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a_name, b_name in (("S1", "S0"), ("S2", "S1"), ("S3", "S2")):
        if a_name not in per_strat or b_name not in per_strat:
            continue
        res = paired_bootstrap(
            [float(r["ndcg@10"]) for r in per_strat[a_name]],
            [float(r["ndcg@10"]) for r in per_strat[b_name]],
            n_resamples=cfg.bootstrap.n_resamples, seed=cfg.seed,
            alpha=cfg.bootstrap.alpha, equivalence_threshold=cfg.bootstrap.equivalence_threshold,
        )
        rows.append(
            {
                "experiment_id": f"{exp_prefix}-{budget}",
                "strategy_a": a_name,
                "strategy_b": b_name,
                "metric": "ndcg", "k": 10, "mean_diff": f"{res.mean_diff:.6f}",
                "ci_low": f"{res.ci_low:.6f}", "ci_high": f"{res.ci_high:.6f}",
                "p_value": f"{res.p_value:.6f}", "n": res.n, "verdict": res.verdict,
            }
        )
    return rows


def _aggregate_slices(
    per_query_rows: list[dict[str, Any]], budget: int, slice_fields: tuple[str, ...], min_n: int = 8
) -> list[dict[str, Any]]:
    target = [r for r in per_query_rows if int(r["chunk_budget"]) == budget]
    strategies = sorted({str(r["strategy"]) for r in target})
    out_rows: list[dict[str, Any]] = []
    for field in slice_fields:
        for strat in strategies:
            buckets: dict[str, list[float]] = {}
            for r in target:
                if str(r["strategy"]) == strat:
                    buckets.setdefault(str(r.get(field, "unknown")), []).append(float(r["ndcg@10"]))
            merged: dict[str, list[float]] = {}
            for name, vals in buckets.items():
                key = f"{field}:{name}" if len(vals) >= min_n else f"{field}:other"
                merged.setdefault(key, []).extend(vals)
            for slice_name, vals in sorted(merged.items()):
                out_rows.append(
                    {
                        "slice": slice_name, "strategy": strat, "chunk_budget": budget,
                        "ndcg@10": f"{(sum(vals) / len(vals)):.6f}", "n": len(vals),
                    }
                )
    return out_rows


def _build_contexts(
    cfg: AppConfig,
    root_dir: Path,
    client: SiliconFlowClient,
    allow_placeholder: bool,
    budgets: tuple[int, ...] | None = None,
) -> dict[int, BudgetContext]:
    target_budgets = budgets or tuple(
        sorted({*cfg.experiments.e1.budgets, cfg.experiments.e2.budget, cfg.experiments.e5.budget})
    )
    contexts: dict[int, BudgetContext] = {}
    for budget in target_budgets:
        chunks = json.loads((root_dir / f"data/chunks_{budget}.json").read_text(encoding="utf-8"))
        text_map = {str(c["chunk_id"]): str(c["text"]) for c in chunks}
        contexts[budget] = BudgetContext(
            budget, chunks, text_map, BM25Index.build(chunks),
            DenseIndex.build(chunks, client, allow_placeholder=allow_placeholder),
        )
    return contexts


def _collect_query_hits(
    strat: str, outputs: list[StrategyOutput], queries: list[dict[str, Any]],
    text_map: dict[str, str], top_k: int, budget: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for q, out in zip(queries, outputs, strict=True):
        hits_payload = [
            {
                "chunk_id": h.chunk_id,
                "rank": h.rank,
                "score": round(float(h.score), 6),
                "matched_golds": find_matched_golds(text_map.get(h.chunk_id, ""), q["gold"]),
            }
            for h in out.hits[:top_k]
        ]
        rows.append(
            {
                "qid": q["qid"],
                "strategy": strat,
                "chunk_budget": budget,
                "hits": hits_payload,
            }
        )
    return rows


def _record_budget_strategy(
    strat: str, budget: int, available: bool, outputs: list[StrategyOutput],
    idx_ms: list[float] | None, e2e_ms: list[float] | None, q_toks: int, c_toks: int,
    ctx: BudgetContext, queries: list[dict[str, Any]], cfg: AppConfig,
    p_embed: float, p_rerank: float, exp_prefix: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    if not available:
        na_rows = [
            _build_metric_row(
                exp_id=f"{exp_prefix}-{budget}-{strat}-k{k}", strategy=strat, budget=budget, k=k,
                per_query_scores=None, idx_ms=None, e2e_ms=None, theory_cost=None,
                n_queries=len(queries),
            )
            for k in cfg.strategies.k
        ]
        return na_rows, [], None
    scored = _score_strategy_queries(
        strat, outputs, queries, ctx.text_map, cfg.strategies.k, budget
    )
    cost_row = compute_cost_row(
        strategy=strat, chunk_budget=budget, query_tokens=q_toks, candidate_tokens=c_toks,
        embed_price_per_1m=p_embed, rerank_price_per_1m=p_rerank,
        paid_query_tokens=0, paid_candidate_tokens=0, n_queries=len(queries),
    )
    m_rows = [
        _build_metric_row(
            exp_id=f"{exp_prefix}-{budget}-{strat}-k{k}", strategy=strat, budget=budget, k=k,
            per_query_scores=scored, idx_ms=idx_ms, e2e_ms=e2e_ms,
            theory_cost=cost_row["theory_cost_per_1k"], n_queries=len(queries),
        )
        for k in cfg.strategies.k
    ]
    return m_rows, scored, cost_row


def _run_budget_eval(
    cfg: AppConfig, ctx: BudgetContext, queries: list[dict[str, Any]],
    q_embed_e2e_ms: list[float], q_toks: int, client: SiliconFlowClient,
    cache: CacheStore | None, allow_placeholder: bool, p_embed: float, p_rerank: float,
    degrade_on_error: bool, fresh_latency: bool, exp_prefix: str = "E1",
) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]],
    list[dict[str, Any]], dict[str, Any], bool
]:
    q_texts = [str(q["query"]) for q in queries]
    s0_s2, s2_pools = _evaluate_s0_to_s2(
        ctx, queries, q_texts, q_embed_e2e_ms, q_toks, client, cfg
    )
    s3_res = _evaluate_s3_pool(
        ctx, queries, s2_pools, s0_s2["S2"]["idx_ms"], s0_s2["S2"]["e2e_ms"],
        client, cache, cfg.models.rerank, cfg.strategies.rerank_pool, max(cfg.strategies.k),
        allow_placeholder, degrade_on_error, fresh_latency,
    )
    m_rows, pq_rows, hit_rows, c_rows, per_strat = [], [], [], [], {}
    top_hit_k = max(cfg.strategies.k)
    for strat in cfg.strategies.enabled:
        if strat in ("S0", "S1", "S2"):
            item = s0_s2[strat]
            avail, outs, ims, ems, qt, ct = (
                True, item["outputs"], item["idx_ms"], item["e2e_ms"], item["q_toks"], 0
            )
        else:
            avail, outs, ims, ems, qt, ct = (
                s3_res["available"], s3_res["outputs"], s3_res["idx_ms"],
                s3_res["e2e_ms"], s0_s2["S2"]["q_toks"], s3_res["c_toks"],
            )
        mr, scored, cr = _record_budget_strategy(
            strat, ctx.budget, avail, outs, ims, ems, qt, ct,
            ctx, queries, cfg, p_embed, p_rerank, exp_prefix,
        )
        m_rows.extend(mr)
        pq_rows.extend(scored)
        if exp_prefix == "E1" and avail:
            hit_rows.extend(
                _collect_query_hits(strat, outs, queries, ctx.text_map, top_hit_k, ctx.budget)
            )
        if cr is not None:
            c_rows.append(cr)
            per_strat[strat] = scored
    s_rows = _compute_stats_rows(exp_prefix, ctx.budget, per_strat, cfg)
    s2_meta = {
        "pools": s2_pools,
        "idx_ms": s0_s2["S2"]["idx_ms"],
        "e2e_ms": s0_s2["S2"]["e2e_ms"],
        "q_toks": s0_s2["S2"]["q_toks"],
        "hit_rows": hit_rows,
    }
    return m_rows, s_rows, pq_rows, c_rows, s2_meta, (not s3_res["available"])


def _run_e2_block(
    cfg: AppConfig, ctx: BudgetContext, queries: list[dict[str, Any]],
    s2_meta: dict[str, Any], client: SiliconFlowClient, cache: CacheStore | None,
    p_embed: float, p_rerank: float, allow_placeholder: bool,
    degrade_on_error: bool, fresh_latency: bool,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pool in cfg.experiments.e2.pools:
        res = _evaluate_s3_pool(
            ctx, queries, s2_meta["pools"], s2_meta["idx_ms"], s2_meta["e2e_ms"],
            client, cache, cfg.models.rerank, pool, max(cfg.strategies.k),
            allow_placeholder, degrade_on_error, fresh_latency,
        )
        if not res["available"]:
            rows.append(
                {
                    "experiment_id": f"E2-{ctx.budget}-P{pool}", "rerank_pool": pool,
                    "chunk_budget": ctx.budget, "ndcg@10": "N/A", "e2e_p95_ms": "N/A",
                    "theory_cost_per_1k": "N/A", "n": len(queries),
                }
            )
            continue
        scored = _score_strategy_queries(
            "S3", res["outputs"], queries, ctx.text_map, (10,), ctx.budget
        )
        cost_row = compute_cost_row(
            strategy="S3", chunk_budget=ctx.budget, query_tokens=s2_meta["q_toks"],
            candidate_tokens=res["c_toks"], embed_price_per_1m=p_embed,
            rerank_price_per_1m=p_rerank, paid_query_tokens=0, paid_candidate_tokens=0,
            n_queries=len(queries),
        )
        rows.append(
            {
                "experiment_id": f"E2-{ctx.budget}-P{pool}", "rerank_pool": pool,
                "chunk_budget": ctx.budget,
                "ndcg@10": f"{sum(float(r['ndcg@10']) for r in scored) / len(scored):.6f}",
                "e2e_p95_ms": f"{summarize_latencies(res['e2e_ms'])['p95_ms']:.3f}",
                "theory_cost_per_1k": f"{cost_row['theory_cost_per_1k']:.4f}",
                "n": len(queries),
            }
        )
    return rows


def _run_e5_if_present(
    cfg: AppConfig, root_dir: Path, contexts: dict[int, BudgetContext],
    client: SiliconFlowClient, cache: CacheStore | None, allow_placeholder: bool,
    p_embed: float, p_rerank: float, degrade_on_error: bool, fresh_latency: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    syn_path = root_dir / cfg.queries.synthetic
    if not syn_path.is_file():
        return [], []
    syn_queries = load_queries_jsonl(syn_path)
    syn_texts = [str(q["query"]) for q in syn_queries]
    q_ms, q_toks = _measure_query_embed_e2e(
        syn_texts, client, cache, cfg, allow_placeholder, fresh_latency
    )
    syn_cfg = AppConfig(
        seed=cfg.seed, corpus=cfg.corpus, chunk=cfg.chunk, queries=cfg.queries,
        strategies=cfg.strategies, models=cfg.models, retry=cfg.retry,
        experiments=ExperimentsConfig(
            e1=cfg.experiments.e1, e2=cfg.experiments.e2,
            e4=cfg.experiments.e4, e5=cfg.experiments.e5,
        ),
        bootstrap=cfg.bootstrap, cache=cfg.cache,
    )
    m_e5, s_e5, _, _, _, _ = _run_budget_eval(
        syn_cfg, contexts[cfg.experiments.e5.budget], syn_queries, q_ms, q_toks,
        client, cache, allow_placeholder, p_embed, p_rerank,
        degrade_on_error, fresh_latency, exp_prefix="E5",
    )
    return m_e5, s_e5


def _build_manifest(
    cfg: AppConfig, config_path: Path, root_dir: Path,
    allow_placeholder: bool, s3_degraded: bool, fresh_latency: bool,
) -> dict[str, Any]:
    return {
        "offline_mode": allow_placeholder,
        "s3_degraded": s3_degraded,
        "fresh_latency": fresh_latency,
        "corpus_sha256_8": _sha256_prefix(root_dir / cfg.corpus.path),
        "queries_manual_sha256_8": _sha256_prefix(root_dir / cfg.queries.manual),
        "queries_synthetic_sha256_8": _sha256_prefix(root_dir / cfg.queries.synthetic),
        "config_sha256_8": _sha256_prefix(config_path),
        "models": {
            "embed": cfg.models.embed, "rerank": cfg.models.rerank, "generate": cfg.models.generate,
        },
        "tokenizer": active_tokenizer_name(),
        "segmenter": active_segmenter_name(),
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "os": platform.platform(),
        "cpu": platform.machine(),
        "seed": cfg.seed,
    }


def _write_all_outputs(
    out_dir: Path, m_e1: list[dict[str, Any]], s_e1: list[dict[str, Any]],
    e2_rows: list[dict[str, Any]], slice_rows: list[dict[str, Any]],
    c_rows: list[dict[str, Any]], e5_metrics: list[dict[str, Any]],
    e5_stats: list[dict[str, Any]], pq_e1: list[dict[str, Any]],
    hit_rows: list[dict[str, Any]], manifest: dict[str, Any],
) -> None:
    _write_csv(out_dir / "metrics_e1.csv", _METRIC_COLS, m_e1)
    _write_csv(out_dir / "stats_e1.csv", _STAT_COLS, s_e1)
    _write_csv(
        out_dir / "metrics_e2.csv",
        [
            "experiment_id", "rerank_pool", "chunk_budget",
            "ndcg@10", "e2e_p95_ms", "theory_cost_per_1k", "n",
        ],
        e2_rows,
    )
    _write_csv(
        out_dir / "slices.csv", ["slice", "strategy", "chunk_budget", "ndcg@10", "n"], slice_rows
    )
    _write_csv(
        out_dir / "cost.csv",
        [
            "strategy", "chunk_budget", "query_tokens",
            "candidate_tokens", "theory_cost_per_1k", "paid_cost_per_1k",
        ],
        c_rows,
    )
    if e5_metrics:
        _write_csv(out_dir / "metrics_e5.csv", _METRIC_COLS, e5_metrics)
        _write_csv(out_dir / "stats_e5.csv", _STAT_COLS, e5_stats)
    atomic_write_text(
        out_dir / "per_query.jsonl",
        "\n".join(json.dumps(r, ensure_ascii=False) for r in pq_e1) + "\n",
    )
    if hit_rows:
        atomic_write_text(
            out_dir / "per_query_hits.jsonl",
            "\n".join(json.dumps(r, ensure_ascii=False) for r in hit_rows) + "\n",
        )
    atomic_write_text(
        out_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )


def _prepare_runtime(
    cfg: AppConfig, env: EnvSettings, pricing_path: Path
) -> tuple[float, float, bool, CacheStore | None, SiliconFlowClient]:
    pricing = load_pricing(pricing_path)
    p_embed = float(pricing["models"].get(cfg.models.embed, {}).get("input_price", 0.0))
    p_rerank = float(pricing["models"].get(cfg.models.rerank, {}).get("input_price", 0.0))
    allow_placeholder = not bool(env.siliconflow_api_key)
    cache = CacheStore(env.cache_dir) if cfg.cache.enabled else None
    client = SiliconFlowClient(
        env.siliconflow_api_key, env.siliconflow_base_url, cfg.models, cfg.retry, cache
    )
    return p_embed, p_rerank, allow_placeholder, cache, client


def _normalize_exp_filter(exp: str | None) -> str:
    val = "all" if exp is None else str(exp).strip().lower()
    if val not in {"all", "e1", "e2", "e4", "e5"}:
        raise ConfigError(
            f"Unsupported exp '{exp}', allowed: all, e1, e2, e4, e5",
            code="ERR_CONFIG_INVALID",
        )
    return val


def _select_budgets_for_exp(cfg: AppConfig, exp_mode: str) -> tuple[int, ...]:
    if exp_mode == "e1":
        return tuple(sorted(set(cfg.experiments.e1.budgets)))
    if exp_mode in {"e2", "e4"}:
        return (cfg.experiments.e2.budget,)
    if exp_mode == "e5":
        return (cfg.experiments.e5.budget,)
    return tuple(
        sorted({*cfg.experiments.e1.budgets, cfg.experiments.e2.budget, cfg.experiments.e5.budget})
    )


def _emit_progress(
    cb: Callable[[str, float, dict[str, Any]], None] | None,
    stage: str,
    progress: float,
    **details: Any,
) -> None:
    if cb is not None:
        cb(stage, progress, details)


def _run_manual_suite(
    cfg: AppConfig, root_dir: Path, contexts: dict[int, BudgetContext],
    client: SiliconFlowClient, cache: CacheStore | None, allow_placeholder: bool,
    p_embed: float, p_rerank: float, degrade_rerank_on_error: bool,
    fresh_latency: bool, exp_mode: str,
    progress_cb: Callable[[str, float, dict[str, Any]], None] | None = None,
) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]],
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]],
    list[dict[str, Any]], bool,
]:
    manual_queries = load_queries_jsonl(root_dir / cfg.queries.manual)
    q_texts = [str(q["query"]) for q in manual_queries]
    q_embed_ms, q_toks = _measure_query_embed_e2e(
        q_texts, client, cache, cfg, allow_placeholder, fresh_latency
    )
    budgets = (
        cfg.experiments.e1.budgets if exp_mode in {"all", "e1"} else (cfg.experiments.e2.budget,)
    )
    m_e1, s_e1, pq_e1, hit_rows, c_rows, s2_meta_map, s3_degraded = [], [], [], [], [], {}, False
    for idx, budget in enumerate(budgets):
        _emit_progress(progress_cb, f"e1_{budget}", 0.25 + 0.1 * idx, budget=budget)
        mr, sr, pqr, cr, s2_meta, deg = _run_budget_eval(
            cfg, contexts[budget], manual_queries, q_embed_ms, q_toks,
            client, cache, allow_placeholder, p_embed, p_rerank,
            degrade_rerank_on_error, fresh_latency,
        )
        m_e1.extend(mr)
        s_e1.extend(sr)
        pq_e1.extend(pqr)
        hit_rows.extend(s2_meta.get("hit_rows", []))
        c_rows.extend(cr)
        s2_meta_map[budget] = s2_meta
        s3_degraded = s3_degraded or deg
    e2_b = cfg.experiments.e2.budget
    e2_rows: list[dict[str, Any]] = []
    if exp_mode in {"all", "e2"}:
        _emit_progress(progress_cb, "e2", 0.60, budget=e2_b)
        e2_rows = _run_e2_block(
            cfg, contexts[e2_b], manual_queries, s2_meta_map[e2_b], client, cache,
            p_embed, p_rerank, allow_placeholder, degrade_rerank_on_error, fresh_latency,
        )
    slice_rows: list[dict[str, Any]] = []
    if exp_mode in {"all", "e4"}:
        _emit_progress(progress_cb, "e4", 0.72, budget=e2_b)
        slice_rows = _aggregate_slices(pq_e1, e2_b, cfg.experiments.e4.slice_by)
    return m_e1, s_e1, e2_rows, slice_rows, c_rows, pq_e1, hit_rows, s3_degraded


def run_experiments(
    cfg: AppConfig, env: EnvSettings, config_path: Path, pricing_path: Path,
    *, root_dir: Path, out_dir: Path, degrade_rerank_on_error: bool = True,
    fresh_latency: bool = False, exp: str | None = None,
    progress_cb: Callable[[str, float, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run configured experiments (all, e1, e2, e4, or e5) and write CSV/JSONL/manifest."""
    exp_mode = _normalize_exp_filter(exp)
    out_dir.mkdir(parents=True, exist_ok=True)
    _emit_progress(progress_cb, "prepare", 0.12, exp=exp_mode)
    p_embed, p_rerank, allow_placeholder, cache, client = _prepare_runtime(cfg, env, pricing_path)
    _emit_progress(progress_cb, "build_contexts", 0.20)
    contexts = _build_contexts(
        cfg, root_dir, client, allow_placeholder, _select_budgets_for_exp(cfg, exp_mode)
    )
    m_e1, s_e1, e2_rows, slice_rows, c_rows, pq_e1, hit_rows, s3_degraded = (
        ([], [], [], [], [], [], [], False)
        if exp_mode == "e5"
        else _run_manual_suite(
            cfg, root_dir, contexts, client, cache, allow_placeholder,
            p_embed, p_rerank, degrade_rerank_on_error, fresh_latency, exp_mode, progress_cb,
        )
    )
    e5_metrics, e5_stats = ([], [])
    if exp_mode in {"all", "e5"}:
        _emit_progress(progress_cb, "e5", 0.82)
        e5_metrics, e5_stats = _run_e5_if_present(
            cfg, root_dir, contexts, client, cache, allow_placeholder,
            p_embed, p_rerank, degrade_rerank_on_error, fresh_latency,
        )
    _emit_progress(progress_cb, "write_outputs", 0.92)
    manifest = _build_manifest(
        cfg, config_path, root_dir, allow_placeholder, s3_degraded, fresh_latency
    )
    manifest["exp_filter"] = exp_mode
    _write_all_outputs(
        out_dir, m_e1, s_e1, e2_rows, slice_rows, c_rows,
        e5_metrics, e5_stats, pq_e1, hit_rows, manifest,
    )
    return {
        "manifest": manifest, "metrics_e1": m_e1, "stats_e1": s_e1, "metrics_e2": e2_rows,
        "slices": slice_rows, "cost": c_rows, "metrics_e5": e5_metrics, "stats_e5": e5_stats,
    }

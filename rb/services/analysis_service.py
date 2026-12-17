"""Diagnostic analysis services: config listing, run estimation, diff, and bad-case drilldown."""

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from rb.clients.cache import CacheStore, make_embed_key
from rb.config import AppConfig, load_config, load_env_settings
from rb.corpus.validate import load_queries_jsonl
from rb.errors import StateConflictError
from rb.eval.cost import load_pricing
from rb.eval.metrics import find_matched_golds
from rb.services.replay_service import replay_query_hits_from_cache
from rb.services.run_state_service import validate_run_id

_DEFAULT_DASHBOARD = "http://127.0.0.1:8765"


def _snap_dir(root: Path, run_id: str) -> Path:
    rid = validate_run_id(run_id)
    path = root.resolve() / "out/runs" / rid
    if not path.is_dir():
        raise StateConflictError(f"Run not found: {rid}", code="ERR_STATE_RUN_NOT_FOUND")
    return path


def _read_csv(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _load_query_meta(base: Path, snap_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    q_map: dict[str, dict[str, Any]] = {}
    target_hash = ""
    if snap_dir is not None and (snap_dir / "manifest.json").is_file():
        manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
        target_hash = str(manifest.get("queries_manual_sha256_8") or "")
    if target_hash:
        for rel in ("data/queries_manual.jsonl", "data/queries_m05.jsonl"):
            p = base / rel
            if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()[:8] == target_hash:
                for row in load_queries_jsonl(p):
                    q_map[str(row["qid"])] = row
                break
    fallback_rels = (
        "data/queries_manual.jsonl",
        "data/queries_synthetic.jsonl",
        "data/queries_m05.jsonl",
    )
    for rel in fallback_rels:
        p = base / rel
        if p.is_file():
            for row in load_queries_jsonl(p):
                q_map.setdefault(str(row["qid"]), row)
    return q_map


def list_configs(root: Path) -> list[dict[str, Any]]:
    """List runnable experiment configs under configs/ excluding pricing.json."""
    cfg_dir = root.resolve() / "configs"
    if not cfg_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(cfg_dir.glob("*.json")):
        if path.name == "pricing.json":
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        out.append(
            {
                "name": path.name,
                "path": f"configs/{path.name}",
                "budgets": raw.get("chunk", {}).get("budgets", []),
                "rerank_pool": raw.get("strategies", {}).get("rerank_pool", 20),
                "models": raw.get("models", {}),
            }
        )
    return out


def _build_estimated_cfg(
    base: Path, config_path: Path, overrides: dict[str, Any] | None
) -> AppConfig:
    env = load_env_settings(None)
    cfg_abs = config_path if config_path.is_absolute() else (base / config_path)
    cfg = load_config(cfg_abs, env=env)
    if not overrides:
        return cfg
    raw = json.loads(cfg_abs.read_text(encoding="utf-8"))
    if overrides.get("budgets") is not None:
        budgets = [int(b) for b in overrides["budgets"]]
        raw["chunk"]["budgets"] = budgets
        raw["experiments"]["e1"]["budgets"] = budgets
    if overrides.get("rerank_pool") is not None:
        raw["strategies"]["rerank_pool"] = int(overrides["rerank_pool"])
    tmp_path = base / "out/.estimate_tmp.json"
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path.write_text(json.dumps(raw), encoding="utf-8")
    try:
        return load_config(tmp_path, env=env)
    finally:
        tmp_path.unlink(missing_ok=True)


def _collect_estimate_texts(
    base: Path, cfg: AppConfig, exp_mode: str
) -> tuple[list[int], list[dict[str, Any]], list[str]]:
    budgets = (
        cfg.experiments.e1.budgets if exp_mode in {"all", "e1"}
        else ([cfg.experiments.e5.budget] if exp_mode == "e5" else [cfg.experiments.e2.budget])
    )
    texts: list[str] = []
    for b in budgets:
        cf = base / f"data/chunks_{b}.json"
        if cf.is_file():
            texts.extend(str(c["text"]) for c in json.loads(cf.read_text(encoding="utf-8")))
    q_path = base / (cfg.queries.synthetic if exp_mode == "e5" else cfg.queries.manual)
    queries = load_queries_jsonl(q_path) if q_path.is_file() else []
    texts.extend(str(q["query"]) for q in queries)
    return list(budgets), queries, list(dict.fromkeys(texts))


def estimate_run(
    root: Path, config_path: Path, *, exp: str = "all",
    overrides: dict[str, Any] | None = None, fresh_latency: bool = False,
    dashboard_base: str = _DEFAULT_DASHBOARD,
) -> dict[str, Any]:
    """Estimate cache hits, remaining API calls, and theoretical CNY cost before starting a run."""
    base = root.resolve()
    env = load_env_settings(None)
    cfg = _build_estimated_cfg(base, config_path, overrides)
    pricing = load_pricing(base / "configs/pricing.json")
    p_embed = float(pricing["models"].get(cfg.models.embed, {}).get("input_price", 0.0))
    p_rerank = float(pricing["models"].get(cfg.models.rerank, {}).get("input_price", 0.0))
    cache = CacheStore(env.cache_dir)
    exp_mode = exp.strip().lower()
    budgets, queries, uniq_texts = _collect_estimate_texts(base, cfg, exp_mode)
    cached = sum(
        1 for t in uniq_texts
        if cache.get_embedding(make_embed_key(cfg.models.embed, t)) is not None
    )
    missing = len(uniq_texts) - cached
    rr_est = len(queries) * len(budgets) if exp_mode in {"all", "e1", "e4", "e5"} else 0
    if exp_mode in {"all", "e2"}:
        rr_est += len(queries) * len(cfg.experiments.e2.pools)
    est_cost = round(
        (len(queries) * 35 * p_embed + rr_est * cfg.strategies.rerank_pool * 350 * p_rerank)
        / 1_000_000.0,
        4,
    )
    hit_rate = round(cached / max(len(uniq_texts), 1), 4)
    offline = not bool(env.siliconflow_api_key)
    summary_md = (
        f"预估（`exp={exp_mode}`, budgets=`{budgets}`, "
        f"`rerank_pool={cfg.strategies.rerank_pool}`）：向量 `{len(uniq_texts)}` 条"
        f"（缓存 `{cached}` / 缺 `{missing}`，命中率 `{hit_rate:.1%}`），"
        f"预计重排 `{rr_est}` 次，理论成本 `{0.0 if offline else est_cost}` 元。"
    )
    return {
        "exp": exp_mode, "budgets": budgets, "rerank_pool": cfg.strategies.rerank_pool,
        "fresh_latency": fresh_latency, "offline_mode": offline,
        "embed_total": len(uniq_texts), "embed_cached": cached, "embed_missing": missing,
        "cache_hit_rate": hit_rate, "rerank_requests_estimated": rr_est,
        "estimated_cost_cny": 0.0 if offline else est_cost, "summary_markdown": summary_md,
        "next_actions": ["调用 rb_start_experiment 启动异步实验"],
        "dashboard_url": f"{dashboard_base}/#/runs",
    }


def classify_root_cause(per_strat: dict[str, dict[str, float]]) -> str:
    """Classify per-query failure or degradation cause across S0-S3."""
    s0, s1, s2, s3 = (per_strat.get(s, {}) for s in ("S0", "S1", "S2", "S3"))
    if max((v.get("recall@10", 0.0) for v in per_strat.values()), default=0.0) == 0.0:
        return "召回遗漏"
    s2_ndcg = s2.get("ndcg@10", 0.0)
    if s3 and s2 and s3.get("ndcg@10", s2_ndcg) < s2_ndcg - 0.05:
        return "重排掉分"
    if s2 and s2_ndcg < max(s0.get("ndcg@10", 0.0), s1.get("ndcg@10", 0.0)) - 0.05:
        return "RRF 拖累"
    target = s3.get("ndcg@10", s2.get("ndcg@10", s1.get("ndcg@10", s0.get("ndcg@10", 0.0))))
    return "排序靠后" if target < 0.5 else "正常命中"


def _compute_strategy_deltas(
    snap_a: Path, snap_b: Path, budget: int, k: int
) -> tuple[list[dict[str, Any]], set[str]]:
    def _load(snap: Path) -> dict[str, dict[str, Any]]:
        return {
            str(r["strategy"]): r for r in _read_csv(snap / "metrics_e1.csv")
            if int(r["chunk_budget"]) == budget and int(r["k"]) == k
        }
    m_a, m_b = _load(snap_a), _load(snap_b)
    deltas: list[dict[str, Any]] = []
    for strat in sorted({*m_a.keys(), *m_b.keys()}):
        ra, rb = m_a.get(strat, {}), m_b.get(strat, {})
        na = None if ra.get("ndcg") in (None, "N/A") else float(ra["ndcg"])
        nb = None if rb.get("ndcg") in (None, "N/A") else float(rb["ndcg"])
        pa = None if ra.get("e2e_p95_ms") in (None, "N/A") else float(ra["e2e_p95_ms"])
        pb = None if rb.get("e2e_p95_ms") in (None, "N/A") else float(rb["e2e_p95_ms"])
        deltas.append(
            {
                "strategy": strat, "ndcg_a": na, "ndcg_b": nb,
                "ndcg_delta": None if (na is None or nb is None) else round(nb - na, 6),
                "e2e_p95_a": pa, "e2e_p95_b": pb,
                "e2e_p95_delta_ms": None if (pa is None or pb is None) else round(pb - pa, 3),
            }
        )
    return deltas, set(m_a.keys()) & set(m_b.keys())


def _compute_query_deltas(
    snap_a: Path, snap_b: Path, budget: int, primary_strat: str, q_meta: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    pq_a = {
        (str(r["qid"]), str(r["strategy"])): r for r in _read_jsonl(snap_a / "per_query.jsonl")
        if int(r.get("chunk_budget", -1)) == budget
    }
    pq_b = {
        (str(r["qid"]), str(r["strategy"])): r for r in _read_jsonl(snap_b / "per_query.jsonl")
        if int(r.get("chunk_budget", -1)) == budget
    }
    diffs: list[dict[str, Any]] = []
    wins = ties = losses = 0
    for qid in sorted({q for q, _ in pq_a} & {q for q, _ in pq_b}):
        ra, rb = pq_a.get((qid, primary_strat)), pq_b.get((qid, primary_strat))
        if not ra or not rb:
            continue
        da, db = float(ra.get("ndcg@10", 0.0)), float(rb.get("ndcg@10", 0.0))
        delta = round(db - da, 6)
        wins, ties, losses = (
            (wins + (1 if delta > 1e-6 else 0)),
            (ties + (1 if abs(delta) <= 1e-6 else 0)),
            (losses + (1 if delta < -1e-6 else 0)),
        )
        diffs.append(
            {
                "qid": qid, "strategy": primary_strat,
                "query": q_meta.get(qid, {}).get("query", ""),
                "style": ra.get("style", ""), "category": ra.get("category", ""),
                "ndcg_a": da, "ndcg_b": db, "delta": delta,
            }
        )
    return diffs, {"wins": wins, "ties": ties, "losses": losses}


def diff_runs(
    root: Path, run_a: str, run_b: str, *, budget: int = 512, k: int = 10,
    dashboard_base: str = _DEFAULT_DASHBOARD,
) -> dict[str, Any]:
    """Compare two run snapshots across headline E1 metrics, manifest, and per-query deltas."""
    base = root.resolve()
    snap_a, snap_b = _snap_dir(base, run_a), _snap_dir(base, run_b)
    deltas, shared = _compute_strategy_deltas(snap_a, snap_b, budget, k)
    primary = "S3" if "S3" in shared else ("S2" if "S2" in shared else "S0")
    q_diffs, wtl = _compute_query_deltas(
        snap_a, snap_b, budget, primary, _load_query_meta(base, snap_b)
    )
    regressions = sorted([q for q in q_diffs if q["delta"] < -1e-6], key=lambda x: x["delta"])[:10]
    improvements = sorted([q for q in q_diffs if q["delta"] > 1e-6], key=lambda x: -x["delta"])[:10]
    ma_p, mb_p = snap_a / "manifest.json", snap_b / "manifest.json"
    man_a = json.loads(ma_p.read_text(encoding="utf-8")) if ma_p.is_file() else {}
    man_b = json.loads(mb_p.read_text(encoding="utf-8")) if mb_p.is_file() else {}
    delta_txt = ", ".join(
        f"{d['strategy']}: `{d['ndcg_delta']:+.6f}`" for d in deltas if d["ndcg_delta"] is not None
    )
    summary_md = (
        f"对比 `{run_a}` vs `{run_b}`（分块 `{budget}`）：{delta_txt or '无同策略可比数据'}；"
        f"`{primary}` 胜 `{wtl['wins']}` / 平 `{wtl['ties']}` / 负 `{wtl['losses']}`。"
    )
    return {
        "run_a": run_a, "run_b": run_b, "budget": budget, "k": k, "primary_strategy": primary,
        "manifest_diff": {
            "config_changed": man_a.get("config_sha256_8") != man_b.get("config_sha256_8"),
            "corpus_changed": man_a.get("corpus_sha256_8") != man_b.get("corpus_sha256_8"),
            "models_a": man_a.get("models", {}), "models_b": man_b.get("models", {}),
        },
        "strategy_deltas": deltas, "win_tie_loss": wtl, "regressions": regressions,
        "improvements": improvements, "all_query_diffs": sorted(q_diffs, key=lambda x: x["delta"]),
        "summary_markdown": summary_md,
        "next_actions": [
            f"调用 rb_inspect_badcase(run_id='{run_b}', budget={budget})" if regressions
            else "无明显回退样本"
        ],
        "dashboard_url": f"{dashboard_base}/#/compare?a={run_a}&b={run_b}&budget={budget}",
    }


def _group_per_query(
    pq_rows: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, dict[str, float]]], dict[str, dict[str, Any]]]:
    by_qid: dict[str, dict[str, dict[str, float]]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for row in pq_rows:
        qid = str(row["qid"])
        by_qid.setdefault(qid, {})[str(row["strategy"])] = {
            "recall@10": float(row.get("recall@10", 0.0)),
            "mrr@10": float(row.get("mrr@10", 0.0)),
            "ndcg@10": float(row.get("ndcg@10", 0.0)),
        }
        meta[qid] = {
            "category": row.get("category", "unknown"),
            "lang": row.get("lang", "unknown"),
            "style": row.get("style", "unknown"),
        }
    return by_qid, meta


def inspect_badcases(
    root: Path, run_id: str, *, budget: int = 512, strategy: str = "S3",
    root_cause: str | None = None, limit: int = 50, offset: int = 0,
    dashboard_base: str = _DEFAULT_DASHBOARD,
) -> dict[str, Any]:
    """Rank queries by target strategy nDCG@10 ascending with automatic root-cause labels."""
    base = root.resolve()
    snap = _snap_dir(base, run_id)
    pq_rows = [
        r for r in _read_jsonl(snap / "per_query.jsonl") if int(r.get("chunk_budget", -1)) == budget
    ]
    by_qid, meta_by_qid = _group_per_query(pq_rows)
    q_meta = _load_query_meta(base, snap)
    items: list[dict[str, Any]] = []
    cause_counts: dict[str, int] = {}
    for qid, per_strat in by_qid.items():
        cause = classify_root_cause(per_strat)
        cause_counts[cause] = cause_counts.get(cause, 0) + 1
        if root_cause and cause != root_cause:
            continue
        target = per_strat.get(strategy, per_strat.get("S2", per_strat.get("S0", {})))
        q_info = q_meta.get(qid, {})
        items.append(
            {
                "qid": qid, "query": q_info.get("query", ""), "gold": q_info.get("gold", []),
                **meta_by_qid.get(qid, {}), "root_cause": cause,
                "target_ndcg10": target.get("ndcg@10", 0.0), "scores": per_strat,
            }
        )
    items.sort(key=lambda x: (x["target_ndcg10"], x["qid"]))
    safe_off, safe_lim = max(0, offset), max(1, min(limit, 200))
    page = items[safe_off : safe_off + safe_lim]
    top_q = ", ".join(
        f"{it['qid']}({it['root_cause']}, {it['target_ndcg10']:.3f})" for it in page[:5]
    )
    first_qid = page[0]["qid"] if page else "q01"
    return {
        "run_id": run_id, "budget": budget, "strategy": strategy, "total": len(items),
        "cause_counts": cause_counts, "items": page,
        "summary_markdown": (
            f"Run `{run_id}`（`{budget}`, `{strategy}`）共 `{len(items)}` 条，"
            f"前5差：{top_q or '无'}。"
        ),
        "next_actions": [
            f"调用 rb_inspect_badcase(run_id='{run_id}', qid='{first_qid}', budget={budget})"
        ],
        "dashboard_url": (
            f"{dashboard_base}/#/runs/{run_id}/badcases?budget={budget}&qid={first_qid}"
        ),
    }


def _enrich_hits_and_golds(
    strategies: dict[str, dict[str, Any]], chunks: list[dict[str, Any]], golds: list[str]
) -> list[dict[str, Any]]:
    chunk_map = {str(c["chunk_id"]): c for c in chunks}
    for strat_data in strategies.values():
        strat_data["hits"] = [
            {
                **h,
                "doc_id": chunk_map.get(str(h["chunk_id"]), {}).get("doc_id", ""),
                "title_path": chunk_map.get(str(h["chunk_id"]), {}).get("title_path", ""),
                "text": chunk_map.get(str(h["chunk_id"]), {}).get("text", ""),
            }
            for h in strat_data.get("hits", [])
        ]
    gold_chunks: list[dict[str, Any]] = []
    for c in chunks:
        matched = find_matched_golds(str(c["text"]), golds)
        if matched:
            gold_chunks.append(
                {
                    "chunk_id": c["chunk_id"], "doc_id": c["doc_id"],
                    "title_path": c.get("title_path", ""), "matched_golds": matched,
                    "text": c["text"],
                }
            )
    return gold_chunks[:8]


def get_query_hits_detail(
    root: Path, run_id: str, qid: str, *, budget: int = 512,
    dashboard_base: str = _DEFAULT_DASHBOARD,
) -> dict[str, Any]:
    """Return S0-S3 Top-K retrieved chunk details for one query (snapshot or cache replay)."""
    base = root.resolve()
    snap = _snap_dir(base, run_id)
    q_meta = _load_query_meta(base, snap)
    if qid not in q_meta:
        raise StateConflictError(f"Query not found: {qid}", code="ERR_STATE_QUERY_NOT_FOUND")
    q_obj = q_meta[qid]
    golds = [str(g) for g in q_obj.get("gold", [])]
    chunk_file = base / f"data/chunks_{budget}.json"
    chunks = json.loads(chunk_file.read_text(encoding="utf-8")) if chunk_file.is_file() else []
    hits_path = snap / "per_query_hits.jsonl"
    strategies: dict[str, dict[str, Any]] = {}
    source = "snapshot"
    if hits_path.is_file():
        for row in _read_jsonl(hits_path):
            if str(row.get("qid")) == qid and int(row.get("chunk_budget", -1)) == budget:
                strategies[str(row["strategy"])] = {"available": True, "hits": row.get("hits", [])}
    if not strategies:
        strategies, source = replay_query_hits_from_cache(base, snap, q_obj, budget=budget)
    gold_chunks = _enrich_hits_and_golds(strategies, chunks, golds)
    pq_scores = {
        str(r["strategy"]): {
            "recall@10": r.get("recall@10"), "mrr@10": r.get("mrr@10"), "ndcg@10": r.get("ndcg@10")
        }
        for r in _read_jsonl(snap / "per_query.jsonl")
        if str(r.get("qid")) == qid and int(r.get("chunk_budget", -1)) == budget
    }
    cause = classify_root_cause(
        {k: {m: float(v) for m, v in s.items() if v is not None} for k, s in pq_scores.items()}
    ) if pq_scores else "未知"
    return {
        "run_id": run_id, "qid": qid, "budget": budget, "source": source, "root_cause": cause,
        "query": q_obj.get("query", ""), "category": q_obj.get("category", ""),
        "lang": q_obj.get("lang", ""), "style": q_obj.get("style", ""), "gold": golds,
        "scores": pq_scores, "strategies": strategies, "gold_chunks": gold_chunks,
        "summary_markdown": (
            f"`{qid}`（`{budget}`, 根因 `{cause}`, 来源 `{source}`），"
            f"答案分布于 `{len(gold_chunks)}` 块。"
        ),
        "next_actions": [f"对比 {qid} 的 gold_chunks 与 S3 Top-10 召回分块定位原因"],
        "dashboard_url": f"{dashboard_base}/#/runs/{run_id}/badcases?budget={budget}&qid={qid}",
    }

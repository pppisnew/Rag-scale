"""Pipeline orchestration services for corpus preparation, verification, and benchmark runs."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rb.clients.deepseek import DeepSeekClient
from rb.config import load_config, load_env_settings
from rb.corpus.chunk import build_chunks
from rb.corpus.clean import clean_corpus
from rb.corpus.fetch import fetch_sources
from rb.corpus.synthesize import synthesize_queries
from rb.corpus.validate import (
    load_queries_jsonl,
    validate_chunks,
    validate_corpus,
    validate_queries,
    validate_synthetic,
)
from rb.errors import ValidationError
from rb.eval.runner import run_experiments
from rb.report.markdown import render_report
from rb.report.snapshot import publish_snapshot
from rb.report.svg_chart import render_bubble_svg
from rb.services.run_state_service import (
    append_trace,
    make_run_id,
    read_state,
    touch_heartbeat,
    upsert_run_index,
    validate_run_id,
    write_state,
)


def run_fetch(
    config_path: Path,
    sources_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    request_delay_s: float = 0.0,
    resume: bool = False,
) -> dict[str, Any]:
    """Fetch source URLs via r.jina.ai into raw markdown and corpus.json."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    docs = fetch_sources(
        sources_path,
        base / "data/raw",
        base / cfg.corpus.path,
        cfg.models.timeout_s,
        cfg.retry,
        max_docs=cfg.corpus.max_docs,
        max_chars=cfg.corpus.max_chars,
        request_delay_s=request_delay_s,
        resume=resume,
    )
    lang_counts = {
        "zh": sum(1 for d in docs if d.get("lang") == "zh"),
        "en": sum(1 for d in docs if d.get("lang") == "en"),
    }
    return {
        "doc_count": len(docs),
        "total_chars": sum(int(d["char_count"]) for d in docs),
        "lang_counts": lang_counts,
        "corpus_path": str(base / cfg.corpus.path),
    }


def run_clean(
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
) -> dict[str, Any]:
    """Clean raw corpus markdown and write clean_report.json."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    return clean_corpus(
        base / cfg.corpus.path,
        base / "data/raw",
        base / "data/clean_report.json",
    )


def run_chunk(
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
) -> dict[str, Any]:
    """Build chunks across all configured token budgets."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    budgets = sorted({*cfg.chunk.budgets, cfg.experiments.e2.budget})
    counts: dict[str, int] = {}
    for budget in budgets:
        chunks = build_chunks(
            base / cfg.corpus.path,
            base / f"data/chunks_{budget}.json",
            budget,
            cfg.chunk.overlap_ratio,
            cfg.chunk.min_tokens,
        )
        counts[str(budget)] = len(chunks)
    return {"chunk_counts": counts}


def run_verify(
    config_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    strict_manual: bool = False,
) -> dict[str, Any]:
    """Validate manual queries against corpus and all configured chunk budgets."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    corpus = json.loads((base / cfg.corpus.path).read_text(encoding="utf-8"))
    queries = load_queries_jsonl(base / cfg.queries.manual)
    chunks_by_budget = {
        b: json.loads((base / f"data/chunks_{b}.json").read_text(encoding="utf-8"))
        for b in sorted({*cfg.chunk.budgets, cfg.experiments.e2.budget})
    }
    report = validate_queries(queries, corpus, chunks_by_budget, strict_manual=strict_manual)
    if not report["valid"]:
        raise ValidationError(
            "Query validation failed",
            code="ERR_VALIDATION_QUERIES",
            details=report,
        )
    return report


def run_verify_chunks(
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
) -> dict[str, Any]:
    """Validate 3-budget chunk files against PRD FR-D3 criteria."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    budgets = sorted({*cfg.chunk.budgets, cfg.experiments.e2.budget})
    chunks_by_budget: dict[int, list[dict[str, Any]]] = {}
    for b in budgets:
        cpath = base / f"data/chunks_{b}.json"
        if not cpath.is_file():
            raise ValidationError(
                f"Chunks file not found: {cpath}", code="ERR_VALIDATION_MISSING"
            )
        chunks_by_budget[b] = json.loads(cpath.read_text(encoding="utf-8"))
    report = validate_chunks(chunks_by_budget, min_tokens=cfg.chunk.min_tokens)
    if not report["valid"]:
        raise ValidationError(
            "Chunk validation failed",
            code="ERR_VALIDATION_CHUNKS",
            details=report,
        )
    return report


def run_synthesize(
    config_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    target_count: int = 105,
    primary_chunks: int = 40,
) -> dict[str, Any]:
    """Generate validated colloquial synthetic queries via DeepSeek."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    corpus = json.loads((base / cfg.corpus.path).read_text(encoding="utf-8"))
    budgets = sorted({*cfg.chunk.budgets, cfg.experiments.e2.budget})
    chunks_by_budget = {
        b: json.loads((base / f"data/chunks_{b}.json").read_text(encoding="utf-8")) for b in budgets
    }
    manual_qids = {str(r["qid"]) for r in load_queries_jsonl(base / cfg.queries.manual)}
    client = DeepSeekClient(
        env.deepseek_api_key, env.deepseek_base_url, cfg.models.generate,
        cfg.models.timeout_s, cfg.retry,
    )
    rows, stats = synthesize_queries(
        client, chunks_by_budget[cfg.experiments.e5.budget], corpus, chunks_by_budget,
        manual_qids, target_count=target_count, primary_chunks=primary_chunks,
        seed=cfg.seed, out_path=base / cfg.queries.synthetic,
    )
    return {
        "total_queries": len(rows),
        "synthetic_path": str(base / cfg.queries.synthetic),
        **stats,
    }


def run_verify_synthetic(
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
) -> dict[str, Any]:
    """Validate synthetic queries against PRD FR-D5 acceptance criteria."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    corpus = json.loads((base / cfg.corpus.path).read_text(encoding="utf-8"))
    queries = load_queries_jsonl(base / cfg.queries.synthetic)
    manual_qids = {str(r["qid"]) for r in load_queries_jsonl(base / cfg.queries.manual)}
    chunks_by_budget = {
        b: json.loads((base / f"data/chunks_{b}.json").read_text(encoding="utf-8"))
        for b in sorted({*cfg.chunk.budgets, cfg.experiments.e2.budget})
    }
    report = validate_synthetic(queries, corpus, chunks_by_budget, manual_qids)
    if not report["valid"]:
        raise ValidationError(
            "Synthetic query validation failed",
            code="ERR_VALIDATION_SYNTHETIC",
            details=report,
        )
    return report


def run_verify_corpus(
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
) -> dict[str, Any]:
    """Validate corpus and clean_report against PRD FR-D1 and FR-D2 criteria."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    base = root.resolve()
    corpus_path = base / cfg.corpus.path
    if not corpus_path.is_file():
        raise ValidationError(
            f"Corpus file not found: {corpus_path}", code="ERR_VALIDATION_MISSING"
        )
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    report_path = base / "data/clean_report.json"
    clean_report = (
        json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else None
    )
    report = validate_corpus(corpus, clean_report, max_total_chars=cfg.corpus.max_chars)
    if not report["valid"]:
        raise ValidationError(
            "Corpus validation failed",
            code="ERR_VALIDATION_CORPUS",
            details=report,
        )
    return report


def _collect_overview(base: Path, cfg: Any) -> dict[str, Any]:
    corpus = json.loads((base / cfg.corpus.path).read_text(encoding="utf-8"))
    manual = load_queries_jsonl(base / cfg.queries.manual)
    syn_path = base / cfg.queries.synthetic
    syn_count = len(load_queries_jsonl(syn_path)) if syn_path.is_file() else 0
    chunk_counts = {
        str(b): len(json.loads((base / f"data/chunks_{b}.json").read_text(encoding="utf-8")))
        for b in sorted({*cfg.experiments.e1.budgets, cfg.experiments.e2.budget})
    }
    return {
        "doc_count": len(corpus),
        "char_count": sum(int(d["char_count"]) for d in corpus),
        "chunk_counts": chunk_counts,
        "manual_query_count": len(manual),
        "synthetic_query_count": syn_count,
    }


def _finalize_run_record(
    base: Path, rid: str, snap_dir: Path, report_path: Path,
    artifacts: dict[str, Any], exp: str | None, publish_top: bool,
) -> dict[str, Any]:
    if publish_top:
        pub = publish_snapshot(
            rid, snap_dir, base / "out", base / report_path, artifacts["manifest"]
        )
    else:
        upsert_run_index(
            base / "out",
            {
                "run_id": rid, "status": "completed", "exp": exp or "all",
                "offline_mode": bool(artifacts["manifest"].get("offline_mode", False)),
                "config_sha256_8": artifacts["manifest"].get("config_sha256_8"),
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            },
        )
        pub = {
            "run_id": rid,
            "snapshot_dir": str(snap_dir),
            "report_path": str(snap_dir / "report.md"),
        }
    done_ts = datetime.now(UTC).isoformat(timespec="seconds")
    state = read_state(snap_dir) or {"run_id": rid}
    state.update(
        {
            "status": "completed", "stage": "completed", "progress": 1.0,
            "heartbeat_at": done_ts, "finished_at": done_ts,
            "error_code": None, "error_message": None,
        }
    )
    write_state(snap_dir, state)
    append_trace(
        snap_dir, "pipeline_completed", {"offline_mode": artifacts["manifest"]["offline_mode"]}
    )
    return pub


def run_pipeline(
    config_path: Path,
    pricing_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    report_path: Path = Path("docs/report.md"),
    degrade_rerank_on_error: bool = True,
    fresh_latency: bool = False,
    run_id: str | None = None,
    exp: str | None = None,
    publish_top: bool = True,
) -> tuple[dict[str, Any], list[str], str]:
    """Run full or filtered experiment suite, render SVG and Markdown report, publish snapshot."""
    base = root.resolve()
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    rid = validate_run_id(run_id) if run_id else make_run_id()
    snap_dir = base / "out/runs" / rid
    now = datetime.now(UTC).isoformat(timespec="seconds")
    state = read_state(snap_dir) or {"run_id": rid, "created_at": now}
    state.update({"status": "running", "stage": "experiments", "progress": 0.1,
                  "pid": os.getpid(), "heartbeat_at": now})
    write_state(snap_dir, state)
    append_trace(snap_dir, "pipeline_started", {"config": str(config_path), "exp": exp or "all"})
    artifacts = run_experiments(
        cfg, env, config_path, pricing_path, root_dir=base, out_dir=snap_dir,
        degrade_rerank_on_error=degrade_rerank_on_error, fresh_latency=fresh_latency,
        exp=exp, progress_cb=lambda s, p, d: (touch_heartbeat(snap_dir, stage=s, progress=p),
                                              append_trace(snap_dir, f"stage_{s}", d)),
    )
    render_bubble_svg(
        artifacts["metrics_e1"], snap_dir / "figures/quality_latency_cost.svg",
        metrics_e2=artifacts.get("metrics_e2"), default_rerank_pool=cfg.strategies.rerank_pool,
    )
    overview = _collect_overview(base, cfg)
    render_report(
        artifacts, overview=overview, svg_rel_path="../out/figures/quality_latency_cost.svg",
        out_path=snap_dir / "report.md",
    )
    pub = _finalize_run_record(base, rid, snap_dir, report_path, artifacts, exp, publish_top)
    warnings: list[str] = []
    code = "OK"
    if artifacts["manifest"]["offline_mode"]:
        warnings.append("Offline placeholder mode active; S1/S2 scores are not valid conclusions")
        code = "OK_OFFLINE_FALLBACK"
    return {**pub, "manifest": artifacts["manifest"], "overview": overview}, warnings, code

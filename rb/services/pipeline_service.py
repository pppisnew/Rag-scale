"""Pipeline orchestration services for corpus preparation, verification, and benchmark runs."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rb.config import load_config, load_env_settings
from rb.corpus.chunk import build_chunks
from rb.corpus.clean import clean_corpus
from rb.corpus.fetch import fetch_sources
from rb.corpus.validate import load_queries_jsonl, validate_queries
from rb.errors import ValidationError
from rb.eval.runner import run_experiments
from rb.report.markdown import render_report
from rb.report.snapshot import publish_snapshot
from rb.report.svg_chart import render_bubble_svg


def run_fetch(
    config_path: Path,
    sources_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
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
    )
    return {
        "doc_count": len(docs),
        "total_chars": sum(int(d["char_count"]) for d in docs),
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
    config_path: Path, *, root: Path = Path("."), dotenv_path: Path | None = None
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
    report = validate_queries(queries, corpus, chunks_by_budget)
    if not report["valid"]:
        raise ValidationError(
            "Query validation failed",
            code="ERR_VALIDATION_QUERIES",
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


def run_pipeline(
    config_path: Path,
    pricing_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    report_path: Path = Path("docs/report.md"),
    degrade_rerank_on_error: bool = True,
    fresh_latency: bool = False,
) -> tuple[dict[str, Any], list[str], str]:
    """Run full experiment suite, render SVG and Markdown report, and publish snapshot."""
    base = root.resolve()
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
    snap_dir = base / "out/runs" / run_id
    artifacts = run_experiments(
        cfg,
        env,
        config_path,
        pricing_path,
        root_dir=base,
        out_dir=snap_dir,
        degrade_rerank_on_error=degrade_rerank_on_error,
        fresh_latency=fresh_latency,
    )
    render_bubble_svg(artifacts["metrics_e1"], snap_dir / "figures/quality_latency_cost.svg")
    overview = _collect_overview(base, cfg)
    render_report(
        artifacts,
        overview=overview,
        svg_rel_path="../out/figures/quality_latency_cost.svg",
        out_path=snap_dir / "report.md",
    )
    pub = publish_snapshot(
        run_id, snap_dir, base / "out", base / report_path, artifacts["manifest"]
    )
    warnings: list[str] = []
    code = "OK"
    if artifacts["manifest"]["offline_mode"]:
        warnings.append("Offline placeholder mode active; S1/S2 scores are not valid conclusions")
        code = "OK_OFFLINE_FALLBACK"
    return {**pub, "manifest": artifacts["manifest"], "overview": overview}, warnings, code

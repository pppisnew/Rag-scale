"""One-command reproduction entrypoint: python -m rb.report --config configs/default.json."""

import argparse
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rb.config import load_config, load_env_settings
from rb.corpus.validate import load_queries_jsonl
from rb.eval.runner import run_experiments
from rb.report.markdown import render_report
from rb.report.snapshot import publish_snapshot
from rb.report.svg_chart import render_bubble_svg


def collect_overview(root_dir: Path, cfg: Any) -> dict[str, Any]:
    """Summarize corpus, chunk counts, and query counts for report table 1."""
    corpus = json.loads((root_dir / cfg.corpus.path).read_text(encoding="utf-8"))
    manual = load_queries_jsonl(root_dir / cfg.queries.manual)
    syn_path = root_dir / cfg.queries.synthetic
    syn_count = len(load_queries_jsonl(syn_path)) if syn_path.is_file() else 0
    chunk_counts: dict[int, int] = {}
    for budget in sorted({*cfg.experiments.e1.budgets, cfg.experiments.e2.budget}):
        c_path = root_dir / f"data/chunks_{budget}.json"
        chunk_counts[budget] = len(json.loads(c_path.read_text(encoding="utf-8")))
    return {
        "doc_count": len(corpus),
        "char_count": sum(int(d["char_count"]) for d in corpus),
        "chunk_counts": chunk_counts,
        "manual_query_count": len(manual),
        "synthetic_query_count": syn_count,
    }


def main(argv: list[str] | None = None) -> int:
    """Run benchmark and generate report in a single command (FR-V5)."""
    parser = argparse.ArgumentParser(prog="python -m rb.report")
    parser.add_argument("--config", type=Path, default=Path("configs/default.json"))
    parser.add_argument("--pricing", type=Path, default=Path("configs/pricing.json"))
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--dotenv", type=Path, default=None)
    parser.add_argument("--report", type=Path, default=Path("docs/report.md"))
    parser.add_argument(
        "--fresh-latency",
        action="store_true",
        help="Force fresh live API timing instead of reusing cached e2e_ms",
    )
    args = parser.parse_args(argv)

    root = args.root.resolve()
    env = load_env_settings(args.dotenv)
    cfg = load_config(args.config, env=env)
    run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
    snap_dir = root / "out/runs" / run_id
    artifacts = run_experiments(
        cfg,
        env,
        args.config,
        args.pricing,
        root_dir=root,
        out_dir=snap_dir,
        fresh_latency=args.fresh_latency,
    )
    render_bubble_svg(
        artifacts["metrics_e1"],
        snap_dir / "figures/quality_latency_cost.svg",
        metrics_e2=artifacts.get("metrics_e2"),
        default_rerank_pool=cfg.strategies.rerank_pool,
    )
    overview = collect_overview(root, cfg)
    render_report(
        artifacts,
        overview=overview,
        svg_rel_path="../out/figures/quality_latency_cost.svg",
        out_path=snap_dir / "report.md",
    )
    publish_snapshot(run_id, snap_dir, root / "out", root / args.report, artifacts["manifest"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

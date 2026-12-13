"""Headless CLI entrypoint for retrieval-bench."""

import argparse
import sys
from pathlib import Path
from typing import Any

from adapters.cli.envelope import build_envelope, format_json, new_trace_id
from adapters.http.app import serve_dashboard
from rb.errors import RBError
from rb.services.doctor_service import run_doctor
from rb.services.init_service import run_init
from rb.services.pipeline_service import (
    run_chunk,
    run_clean,
    run_fetch,
    run_pipeline,
    run_synthesize,
    run_verify,
    run_verify_chunks,
    run_verify_corpus,
    run_verify_synthetic,
)
from rb.services.run_state_service import get_run_status, start_async_run


def _add_common_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", type=Path, default=Path("configs/default.json"))
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--dotenv", type=Path, default=None)
    p.add_argument("--json", action="store_true", help="Emit structured JSON envelope")


def _add_verify_and_synth_parsers(sub: Any) -> None:
    verify_p = sub.add_parser("verify", help="Validate queries, chunks, or corpus against PRD AC")
    _add_common_args(verify_p)
    verify_p.add_argument(
        "--corpus", action="store_true", help="Validate corpus and clean_report against FR-D1/D2"
    )
    verify_p.add_argument(
        "--chunks", action="store_true", help="Validate 3-budget chunks against FR-D3 AC"
    )
    verify_p.add_argument(
        "--strict-manual", action="store_true", help="Enforce 50-query FR-D4 distribution AC"
    )
    verify_p.add_argument(
        "--synthetic", action="store_true", help="Validate synthetic queries against FR-D5 AC"
    )
    synth_p = sub.add_parser("synthesize", help="Generate synthetic colloquial queries")
    _add_common_args(synth_p)
    synth_p.add_argument("--target", type=int, default=105, help="Target synthetic query count")
    synth_p.add_argument("--chunks-limit", type=int, default=40, help="Primary chunks to sample")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rb", description="RAG retrieval benchmark CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    doc_p = sub.add_parser("doctor", help="Check environment, config, and model probes")
    _add_common_args(doc_p)
    doc_p.add_argument("--probe", action="store_true", help="Run live API connectivity probes")

    init_p = sub.add_parser("init", help="Idempotently initialize workspace directories")
    init_p.add_argument("--root", type=Path, default=Path("."))
    init_p.add_argument("--json", action="store_true", help="Emit structured JSON envelope")

    fetch_p = sub.add_parser("fetch", help="Fetch source URLs via r.jina.ai")
    _add_common_args(fetch_p)
    fetch_p.add_argument("--sources", type=Path, default=Path("data/sources.txt"))
    fetch_p.add_argument("--delay", type=float, default=0.0, help="Delay between live fetches")
    fetch_p.add_argument("--resume", action="store_true", help="Reuse existing corpus entries")

    for name, help_text in (
        ("clean", "Clean and denoise raw corpus markdown"),
        ("chunk", "Chunk corpus across configured budgets"),
    ):
        _add_common_args(sub.add_parser(name, help=help_text))

    _add_verify_and_synth_parsers(sub)

    for name, help_text in (
        ("run", "Run experiments and generate snapshot + report"),
        ("report", "Run full benchmark and publish report"),
    ):
        rp = sub.add_parser(name, help=help_text)
        _add_common_args(rp)
        rp.add_argument("--pricing", type=Path, default=Path("configs/pricing.json"))
        rp.add_argument("--report", type=Path, default=Path("docs/report.md"))
        rp.add_argument(
            "--fresh-latency",
            action="store_true",
            help="Force fresh live API timing instead of reusing cached e2e_ms",
        )
        if name == "run":
            rp.add_argument(
                "--exp", default="all", help="Experiment filter: all, e1, e2, e4, or e5"
            )
            rp.add_argument(
                "--async", dest="run_async", action="store_true",
                help="Start run asynchronously in background and return run_id immediately",
            )
    _add_status_and_serve_parsers(sub)
    return parser


def _add_status_and_serve_parsers(sub: Any) -> None:
    st_p = sub.add_parser("status", help="Inspect async run status and detect stale workers")
    st_p.add_argument("--run-id", required=True, help="Target run identifier")
    st_p.add_argument("--stale-seconds", type=float, default=120.0)
    st_p.add_argument("--root", type=Path, default=Path("."))
    st_p.add_argument("--json", action="store_true", help="Emit structured JSON envelope")

    sv_p = sub.add_parser("serve", help="Serve read-only web dashboard over loopback HTTP")
    sv_p.add_argument("--host", default="127.0.0.1")
    sv_p.add_argument("--port", type=int, default=8765)
    sv_p.add_argument("--root", type=Path, default=Path("."))
    sv_p.add_argument("--json", action="store_true", help="Unused; kept for uniform flags")


def _emit(
    *,
    as_json: bool,
    status: str,
    code: str,
    data: dict[str, Any],
    warnings: list[str],
    trace_id: str,
) -> None:
    if as_json:
        env = build_envelope(
            status=status, code=code, data=data, warnings=warnings, trace_id=trace_id
        )
        sys.stdout.write(format_json(env) + "\n")
        return
    sys.stdout.write(f"[{status.upper()}] {code}\n")
    for warn in warnings:
        sys.stderr.write(f"[WARN] {warn}\n")


def _dispatch_verify(args: argparse.Namespace) -> tuple[dict[str, Any], list[str], str, int]:
    if args.corpus:
        return run_verify_corpus(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.chunks:
        return run_verify_chunks(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.synthetic:
        res = run_verify_synthetic(args.config, root=args.root, dotenv_path=args.dotenv)
        return res, [], "OK", 0
    res = run_verify(
        args.config, root=args.root, dotenv_path=args.dotenv,
        strict_manual=bool(args.strict_manual),
    )
    return res, [], "OK", 0


def _dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], list[str], str, int]:
    if args.command == "doctor":
        data, warnings, code = run_doctor(args.config, dotenv_path=args.dotenv, probe=args.probe)
        return data, warnings, code, (3 if args.probe and not data.get("probe_all_ok") else 0)
    if args.command == "init":
        return run_init(args.root), [], "OK", 0
    if args.command == "fetch":
        data = run_fetch(
            args.config, args.sources, root=args.root, dotenv_path=args.dotenv,
            request_delay_s=float(args.delay), resume=bool(args.resume),
        )
        return data, [], "OK", 0
    if args.command == "clean":
        return run_clean(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.command == "chunk":
        return run_chunk(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.command == "synthesize":
        res = run_synthesize(
            args.config, root=args.root, dotenv_path=args.dotenv,
            target_count=int(args.target), primary_chunks=int(args.chunks_limit),
        )
        return res, [], "OK", 0
    if args.command == "verify":
        return _dispatch_verify(args)
    if args.command in ("run", "report"):
        exp = str(getattr(args, "exp", "all"))
        if args.command == "run" and bool(getattr(args, "run_async", False)):
            state = start_async_run(
                args.config, args.pricing, root=args.root, dotenv_path=args.dotenv,
                report_path=args.report, fresh_latency=bool(args.fresh_latency), exp=exp,
            )
            return state, [], "OK", 0
        data, warnings, code = run_pipeline(
            args.config, args.pricing, root=args.root, dotenv_path=args.dotenv,
            report_path=args.report, fresh_latency=bool(args.fresh_latency), exp=exp,
        )
        return data, warnings, code, 0
    if args.command == "status":
        state = get_run_status(
            args.root, str(args.run_id), stale_after_s=float(args.stale_seconds)
        )
        return state, [], "OK", 0
    if args.command == "serve":
        serve_dashboard(args.root, host=str(args.host), port=int(args.port))
        return {"served": True}, [], "OK", 0
    return {"message": f"Unknown command: {args.command}"}, [], "ERR_CONFIG_INVALID", 2


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning standardized process exit codes."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    trace_id = new_trace_id()
    as_json = bool(getattr(args, "json", False))
    try:
        data, warnings, code, rc = _dispatch(args)
        status = "ok" if rc == 0 else "error"
        _emit(
            as_json=as_json,
            status=status,
            code=code,
            data=data,
            warnings=warnings,
            trace_id=trace_id,
        )
        return rc
    except RBError as exc:
        _emit(
            as_json=as_json,
            status="error",
            code=exc.code,
            data={"message": exc.message, "details": exc.details},
            warnings=[],
            trace_id=trace_id,
        )
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

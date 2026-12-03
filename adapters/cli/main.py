"""Headless CLI entrypoint for retrieval-bench."""

import argparse
import sys
from pathlib import Path
from typing import Any

from adapters.cli.envelope import build_envelope, format_json, new_trace_id
from rb.errors import RBError
from rb.services.doctor_service import run_doctor
from rb.services.init_service import run_init
from rb.services.pipeline_service import (
    run_chunk,
    run_clean,
    run_fetch,
    run_pipeline,
    run_verify,
)


def _add_common_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", type=Path, default=Path("configs/default.json"))
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--dotenv", type=Path, default=None)
    p.add_argument("--json", action="store_true", help="Emit structured JSON envelope")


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

    for name, help_text in (
        ("clean", "Clean and denoise raw corpus markdown"),
        ("chunk", "Chunk corpus across configured budgets"),
        ("verify", "Validate queries and gold substring coverage"),
    ):
        _add_common_args(sub.add_parser(name, help=help_text))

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
    return parser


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


def _dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], list[str], str, int]:
    if args.command == "doctor":
        data, warnings, code = run_doctor(args.config, dotenv_path=args.dotenv, probe=args.probe)
        if args.probe and not data.get("probe_all_ok", False):
            return data, warnings, code, 3
        return data, warnings, code, 0
    if args.command == "init":
        return run_init(args.root), [], "OK", 0
    if args.command == "fetch":
        data = run_fetch(args.config, args.sources, root=args.root, dotenv_path=args.dotenv)
        return data, [], "OK", 0
    if args.command == "clean":
        return run_clean(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.command == "chunk":
        return run_chunk(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.command == "verify":
        return run_verify(args.config, root=args.root, dotenv_path=args.dotenv), [], "OK", 0
    if args.command in ("run", "report"):
        data, warnings, code = run_pipeline(
            args.config,
            args.pricing,
            root=args.root,
            dotenv_path=args.dotenv,
            report_path=args.report,
            fresh_latency=bool(args.fresh_latency),
        )
        return data, warnings, code, 0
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

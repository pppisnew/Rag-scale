"""Detached background worker entrypoint for `rb run --async`."""

import argparse
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

from rb.errors import RBError
from rb.services.pipeline_service import run_pipeline
from rb.services.run_state_service import (
    append_trace,
    read_state,
    touch_heartbeat,
    upsert_run_index,
    write_state,
)


def _build_worker_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m rb.services.run_worker")
    p.add_argument("--run-id", required=True)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--pricing", type=Path, required=True)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--dotenv", type=Path, default=None)
    p.add_argument("--fresh-latency", action="store_true")
    p.add_argument("--exp", default="all")
    p.add_argument("--no-publish", action="store_true")
    return p


def _heartbeat_loop(snap_dir: Path, stop_evt: threading.Event) -> None:
    while not stop_evt.wait(5.0):
        touch_heartbeat(snap_dir)


def _mark_failed(
    base: Path, snap_dir: Path, run_id: str, code: str, message: str
) -> None:
    state = read_state(snap_dir) or {"run_id": run_id, "pid": os.getpid()}
    now = datetime.now(UTC).isoformat(timespec="seconds")
    state.update(
        {
            "status": "failed",
            "stage": "failed",
            "heartbeat_at": now,
            "finished_at": now,
            "error_code": code,
            "error_message": message,
        }
    )
    write_state(snap_dir, state)
    append_trace(snap_dir, "async_run_failed", {"code": code, "message": message})
    upsert_run_index(base / "out", {"run_id": run_id, "status": "failed"})


def main(argv: list[str] | None = None) -> int:
    """Execute pipeline inside detached subprocess while updating state.json."""
    args = _build_worker_parser().parse_args(argv)
    base = args.root.resolve()
    snap_dir = base / "out/runs" / args.run_id
    state = read_state(snap_dir) or {"run_id": args.run_id}
    state.update({"status": "running", "stage": "running", "pid": os.getpid(), "progress": 0.1})
    write_state(snap_dir, state)
    stop_evt = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop, args=(snap_dir, stop_evt), daemon=True)
    hb.start()
    try:
        run_pipeline(
            args.config,
            args.pricing,
            root=base,
            dotenv_path=args.dotenv,
            report_path=args.report,
            fresh_latency=bool(args.fresh_latency),
            run_id=args.run_id,
            exp=str(args.exp),
            publish_top=not bool(args.no_publish),
        )
        return 0
    except RBError as exc:
        _mark_failed(base, snap_dir, args.run_id, exc.code, exc.message)
        return exc.exit_code
    except Exception as exc:
        _mark_failed(base, snap_dir, args.run_id, "ERR_INTERNAL", str(exc))
        return 1
    finally:
        stop_evt.set()


if __name__ == "__main__":
    raise SystemExit(main())

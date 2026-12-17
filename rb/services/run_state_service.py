"""Async run state machine, atomic state/trace persistence, and stale PID detection."""

import json
import os
import re
import signal
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rb.config import load_config, load_env_settings
from rb.corpus.fetch import atomic_write_text
from rb.errors import ConfigError, StateConflictError
from rb.report.snapshot import publish_snapshot

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def make_run_id() -> str:
    """Create a sortable UTC timestamped run identifier."""
    return f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"


def validate_run_id(run_id: str) -> str:
    """Validate run_id characters to prevent path traversal."""
    if not _RUN_ID_RE.fullmatch(run_id):
        raise StateConflictError(f"Invalid run_id: {run_id}", code="ERR_STATE_INVALID_ID")
    return run_id


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write_state(snap_dir: Path, state: dict[str, Any]) -> None:
    """Atomically persist state.json inside a run snapshot directory."""
    snap_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        snap_dir / "state.json", json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    )


def read_state(snap_dir: Path) -> dict[str, Any] | None:
    """Read state.json if present."""
    path = snap_dir / "state.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def touch_heartbeat(
    snap_dir: Path, *, stage: str | None = None, progress: float | None = None
) -> None:
    """Update heartbeat_at and optional stage/progress in state.json."""
    state = read_state(snap_dir)
    if not state or state.get("status") not in {"pending", "running"}:
        return
    state["heartbeat_at"] = _now_iso()
    if stage is not None:
        state["stage"] = stage
    if progress is not None:
        state["progress"] = progress
    write_state(snap_dir, state)


def append_trace(snap_dir: Path, event: str, details: dict[str, Any] | None = None) -> None:
    """Append a redacted structured event line to trace.jsonl."""
    snap_dir.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _now_iso(), "event": event, "details": details or {}}
    with (snap_dir / "trace.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def upsert_run_index(top_out_dir: Path, entry: dict[str, Any]) -> None:
    """Atomically insert or update an entry in out/runs/index.json."""
    index_path = top_out_dir / "runs/index.json"
    entries: list[dict[str, Any]] = []
    if index_path.is_file():
        entries = json.loads(index_path.read_text(encoding="utf-8"))
    run_id = entry["run_id"]
    prev = next((e for e in entries if e.get("run_id") == run_id), None)
    merged = {**(prev or {}), **entry}
    entries = [merged, *(e for e in entries if e.get("run_id") != run_id)]
    atomic_write_text(index_path, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")


def is_pid_alive(pid: int | None) -> bool:
    """Return True if a process with the given PID currently exists."""
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _synthetic_completed_state(snap_dir: Path, run_id: str) -> dict[str, Any]:
    manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
    return {
        "run_id": run_id,
        "status": "completed",
        "stage": "completed",
        "progress": 1.0,
        "pid": None,
        "offline_mode": bool(manifest.get("offline_mode", False)),
        "config_sha256_8": manifest.get("config_sha256_8"),
        "created_at": _now_iso(),
        "heartbeat_at": _now_iso(),
        "error_code": None,
        "error_message": None,
    }


def _heartbeat_age_s(state: dict[str, Any]) -> float:
    hb = state.get("heartbeat_at") or state.get("created_at")
    if not hb:
        return 0.0
    dt = datetime.fromisoformat(str(hb))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return max(0.0, (datetime.now(UTC) - dt).total_seconds())


def get_run_status(root: Path, run_id: str, *, stale_after_s: float = 120.0) -> dict[str, Any]:
    """Load run state and transition dead or timed-out active runs to failed_stale."""
    rid = validate_run_id(run_id)
    base = root.resolve()
    snap_dir = base / "out/runs" / rid
    if not snap_dir.is_dir():
        raise StateConflictError(f"Run not found: {rid}", code="ERR_STATE_RUN_NOT_FOUND")
    state = read_state(snap_dir)
    if state is None:
        if (snap_dir / "manifest.json").is_file():
            return _synthetic_completed_state(snap_dir, rid)
        raise StateConflictError(f"Run state missing: {rid}", code="ERR_STATE_MISSING")
    if state.get("status") in {"pending", "running"}:
        pid = state.get("pid")
        age = _heartbeat_age_s(state)
        if not is_pid_alive(pid) or age > stale_after_s:
            state["status"] = "failed_stale"
            state["stage"] = "stale"
            state["error_code"] = "ERR_STATE_STALE"
            state["error_message"] = f"Worker pid={pid} inactive (heartbeat_age={age:.1f}s)"
            state["finished_at"] = _now_iso()
            write_state(snap_dir, state)
            append_trace(
                snap_dir, "run_failed_stale", {"pid": pid, "heartbeat_age_s": round(age, 2)}
            )
            upsert_run_index(base / "out", {"run_id": rid, "status": "failed_stale"})
    return state


def read_trace_lines(snap_dir: Path, offset: int = 0) -> list[dict[str, Any]]:
    """Read structured trace events starting from 0-based line offset."""
    path = snap_dir / "trace.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    out: list[dict[str, Any]] = []
    for line in lines[max(0, offset) :]:
        if line.strip():
            out.append(json.loads(line))
    return out


def has_active_run(root: Path, *, stale_after_s: float = 120.0) -> dict[str, Any] | None:
    """Return active pending/running state if one exists after stale cleanup."""
    base = root.resolve()
    index_path = base / "out/runs/index.json"
    if not index_path.is_file():
        return None
    for entry in json.loads(index_path.read_text(encoding="utf-8")):
        if entry.get("status") not in {"pending", "running"}:
            continue
        rid = str(entry.get("run_id", ""))
        if not rid or not (base / "out/runs" / rid).is_dir():
            continue
        st = get_run_status(base, rid, stale_after_s=stale_after_s)
        if st.get("status") in {"pending", "running"}:
            return st
    return None


def get_baseline_run_id(root: Path) -> str | None:
    """Return explicitly published baseline run_id or latest completed live run."""
    base = root.resolve()
    b_path = base / "out/baseline.json"
    if b_path.is_file():
        rid = json.loads(b_path.read_text(encoding="utf-8")).get("run_id")
        if rid and (base / "out/runs" / str(rid)).is_dir():
            return str(rid)
    index_path = base / "out/runs/index.json"
    if not index_path.is_file():
        return None
    entries = json.loads(index_path.read_text(encoding="utf-8"))
    for entry in entries:
        if entry.get("status") == "completed" and not entry.get("offline_mode"):
            return str(entry["run_id"])
    for entry in entries:
        if entry.get("status") == "completed":
            return str(entry["run_id"])
    return None


def _apply_overrides(
    base_cfg_path: Path, snap_dir: Path, overrides: dict[str, Any] | None
) -> Path:
    if not overrides:
        return base_cfg_path
    raw = json.loads(base_cfg_path.read_text(encoding="utf-8"))
    if "budgets" in overrides and overrides["budgets"] is not None:
        budgets = [int(b) for b in overrides["budgets"]]
        raw["chunk"]["budgets"] = budgets
        raw["experiments"]["e1"]["budgets"] = budgets
    if "rerank_pool" in overrides and overrides["rerank_pool"] is not None:
        raw["strategies"]["rerank_pool"] = int(overrides["rerank_pool"])
    snap_dir.mkdir(parents=True, exist_ok=True)
    resolved_path = snap_dir / "config_resolved.json"
    atomic_write_text(resolved_path, json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
    return resolved_path


def _spawn_worker_cmd(
    run_id: str, cfg_path: Path, pricing_path: Path, base: Path, report_path: Path,
    exp_mode: str, dotenv_path: Path | None, fresh_latency: bool, publish_top: bool,
) -> list[str]:
    cmd = [
        sys.executable, "-m", "rb.services.run_worker",
        "--run-id", run_id, "--config", str(cfg_path), "--pricing", str(pricing_path),
        "--root", str(base), "--report", str(report_path), "--exp", exp_mode,
    ]
    if dotenv_path is not None:
        dot_abs = dotenv_path if dotenv_path.is_absolute() else (base / dotenv_path)
        cmd.extend(["--dotenv", str(dot_abs)])
    if fresh_latency:
        cmd.append("--fresh-latency")
    if not publish_top:
        cmd.append("--no-publish")
    return cmd


def start_async_run(
    config_path: Path,
    pricing_path: Path,
    *,
    root: Path = Path("."),
    dotenv_path: Path | None = None,
    report_path: Path = Path("docs/report.md"),
    fresh_latency: bool = False,
    exp: str | None = None,
    overrides: dict[str, Any] | None = None,
    publish_top: bool = True,
) -> dict[str, Any]:
    """Validate config/mutex, initialize state.json, and spawn detached worker subprocess."""
    exp_mode = "all" if exp is None else str(exp).strip().lower()
    if exp_mode not in {"all", "e1", "e2", "e4", "e5"}:
        raise ConfigError(
            f"Unsupported exp '{exp}', allowed: all, e1, e2, e4, e5", code="ERR_CONFIG_INVALID"
        )
    base = root.resolve()
    active = has_active_run(base)
    if active is not None:
        raise StateConflictError(
            f"Another experiment is already running: {active['run_id']}",
            code="ERR_STATE_BUSY",
            details={"active_run_id": active["run_id"]},
        )
    cfg_abs = config_path if config_path.is_absolute() else (base / config_path)
    pricing_abs = pricing_path if pricing_path.is_absolute() else (base / pricing_path)
    report_abs = report_path if report_path.is_absolute() else (base / report_path)
    run_id = make_run_id()
    snap_dir = base / "out/runs" / run_id
    effective_cfg = _apply_overrides(cfg_abs, snap_dir, overrides)
    load_config(effective_cfg, env=load_env_settings(dotenv_path))
    now = _now_iso()
    state: dict[str, Any] = {
        "run_id": run_id, "status": "running", "stage": "starting", "progress": 0.0,
        "pid": None, "exp": exp_mode, "publish_top": publish_top,
        "created_at": now, "heartbeat_at": now, "error_code": None, "error_message": None,
    }
    write_state(snap_dir, state)
    append_trace(snap_dir, "async_run_queued", {"config": str(effective_cfg), "exp": exp_mode})
    upsert_run_index(
        base / "out", {"run_id": run_id, "status": "running", "exp": exp_mode, "created_at": now}
    )
    cmd = _spawn_worker_cmd(
        run_id, effective_cfg, pricing_abs, base, report_abs,
        exp_mode, dotenv_path, fresh_latency, publish_top,
    )
    proc = subprocess.Popen(
        cmd, cwd=str(base), start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    state["pid"] = proc.pid
    state["heartbeat_at"] = _now_iso()
    write_state(snap_dir, state)
    return state


def cancel_run(root: Path, run_id: str) -> dict[str, Any]:
    """Terminate an active async worker process and mark the run as cancelled."""
    base = root.resolve()
    rid = validate_run_id(run_id)
    state = get_run_status(base, rid)
    if state.get("status") not in {"pending", "running"}:
        raise StateConflictError(
            f"Run {rid} is not active (status={state.get('status')})",
            code="ERR_STATE_NOT_RUNNING",
        )
    pid = state.get("pid")
    if isinstance(pid, int) and pid > 0:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    now = _now_iso()
    snap_dir = base / "out/runs" / rid
    state.update(
        {
            "status": "cancelled", "stage": "cancelled", "heartbeat_at": now,
            "finished_at": now, "error_code": "ERR_STATE_CANCELLED",
            "error_message": "Cancelled by user or agent",
        }
    )
    write_state(snap_dir, state)
    append_trace(snap_dir, "run_cancelled", {"pid": pid})
    upsert_run_index(base / "out", {"run_id": rid, "status": "cancelled"})
    return state


def publish_run(root: Path, run_id: str) -> dict[str, Any]:
    """Publish a completed run snapshot to top-level out/ and docs/report.md."""
    base = root.resolve()
    rid = validate_run_id(run_id)
    state = get_run_status(base, rid)
    if state.get("status") != "completed":
        raise StateConflictError(
            f"Cannot publish non-completed run {rid} (status={state.get('status')})",
            code="ERR_STATE_NOT_COMPLETED",
        )
    snap_dir = base / "out/runs" / rid
    manifest_path = snap_dir / "manifest.json"
    if not manifest_path.is_file():
        raise StateConflictError(
            f"Manifest missing for run {rid}", code="ERR_STATE_MISSING"
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pub = publish_snapshot(rid, snap_dir, base / "out", base / "docs/report.md", manifest)
    append_trace(snap_dir, "run_published", {"baseline_run_id": rid})
    return {**pub, "baseline_run_id": rid}

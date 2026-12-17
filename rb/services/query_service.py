"""Read-only query and AC verification service over immutable run snapshots."""

import csv
import json
from pathlib import Path
from typing import Any

from rb.errors import StateConflictError
from rb.services.run_state_service import get_baseline_run_id, get_run_status, validate_run_id

_REQUIRED_ARTIFACTS = (
    "manifest.json",
    "metrics_e1.csv",
    "stats_e1.csv",
    "metrics_e2.csv",
    "slices.csv",
    "cost.csv",
    "per_query.jsonl",
    "report.md",
    "figures/quality_latency_cost.svg",
)


def _snap_dir(root: Path, run_id: str) -> Path:
    rid = validate_run_id(run_id)
    path = root.resolve() / "out/runs" / rid
    if not path.is_dir():
        raise StateConflictError(f"Run not found: {rid}", code="ERR_STATE_RUN_NOT_FOUND")
    return path


def _read_csv_if_exists(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _read_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def list_runs(root: Path) -> list[dict[str, Any]]:
    """List recorded runs ordered newest-first, syncing live state and baseline flag."""
    base = root.resolve()
    index_path = base / "out/runs/index.json"
    if not index_path.is_file():
        return []
    entries = json.loads(index_path.read_text(encoding="utf-8"))
    baseline_id = get_baseline_run_id(base)
    out: list[dict[str, Any]] = []
    for entry in entries:
        rid = str(entry.get("run_id", ""))
        item = dict(entry)
        item["is_baseline"] = bool(baseline_id and rid == baseline_id)
        snap = base / "out/runs" / rid
        if rid and (snap / "state.json").is_file():
            st = get_run_status(base, rid)
            item["status"] = st.get("status", item.get("status"))
            item["stage"] = st.get("stage")
            item["progress"] = st.get("progress")
            item["heartbeat_at"] = st.get("heartbeat_at")
            item["exp"] = st.get("exp", item.get("exp", "all"))
        out.append(item)
    return out


def get_run_metrics(root: Path, run_id: str) -> dict[str, list[dict[str, Any]]]:
    """Return E1, E2, and E5 CSV rows for a run snapshot."""
    snap = _snap_dir(root, run_id)
    return {
        "e1": _read_csv_if_exists(snap / "metrics_e1.csv"),
        "e2": _read_csv_if_exists(snap / "metrics_e2.csv"),
        "e5": _read_csv_if_exists(snap / "metrics_e5.csv"),
    }


def get_run_stats(root: Path, run_id: str) -> dict[str, list[dict[str, Any]]]:
    """Return E1 and E5 paired bootstrap statistics rows for a run snapshot."""
    snap = _snap_dir(root, run_id)
    return {
        "e1": _read_csv_if_exists(snap / "stats_e1.csv"),
        "e5": _read_csv_if_exists(snap / "stats_e5.csv"),
    }


def get_run_slices(root: Path, run_id: str) -> list[dict[str, Any]]:
    """Return E4 slice aggregation rows for a run snapshot."""
    return _read_csv_if_exists(_snap_dir(root, run_id) / "slices.csv")


def get_run_cost(root: Path, run_id: str) -> list[dict[str, Any]]:
    """Return theoretical and paid cost rows for a run snapshot."""
    return _read_csv_if_exists(_snap_dir(root, run_id) / "cost.csv")


def get_run_summary(root: Path, run_id: str) -> dict[str, Any]:
    """Return run state, manifest, headline metrics, and artifact availability."""
    base = root.resolve()
    rid = validate_run_id(run_id)
    snap = _snap_dir(base, rid)
    state = get_run_status(base, rid)
    manifest = _read_json_if_exists(snap / "manifest.json") or {}
    e1 = _read_csv_if_exists(snap / "metrics_e1.csv")
    e1_k10 = [r for r in e1 if str(r.get("k")) == "10"]
    return {
        "run_id": rid,
        "state": state,
        "manifest": manifest,
        "e1_k10": e1_k10,
        "stats_e1": _read_csv_if_exists(snap / "stats_e1.csv"),
        "e2": _read_csv_if_exists(snap / "metrics_e2.csv"),
        "e5_k10": [
            r for r in _read_csv_if_exists(snap / "metrics_e5.csv") if str(r.get("k")) == "10"
        ],
        "stats_e5": _read_csv_if_exists(snap / "stats_e5.csv"),
        "has_report": (snap / "report.md").is_file(),
        "has_figure": (snap / "figures/quality_latency_cost.svg").is_file(),
    }


def get_run_queries(
    root: Path,
    run_id: str,
    *,
    strategy: str | None = None,
    chunk_budget: int | None = None,
    category: str | None = None,
    lang: str | None = None,
    style: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter and paginate per-query evaluation records from per_query.jsonl."""
    path = _snap_dir(root, run_id) / "per_query.jsonl"
    if not path.is_file():
        return {"total": 0, "limit": limit, "offset": offset, "items": []}
    matched: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if strategy and row.get("strategy") != strategy:
            continue
        if chunk_budget is not None and int(row.get("chunk_budget", -1)) != chunk_budget:
            continue
        if category and row.get("category") != category:
            continue
        if lang and row.get("lang") != lang:
            continue
        if style and row.get("style") != style:
            continue
        matched.append(row)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 1000))
    return {
        "total": len(matched),
        "limit": safe_limit,
        "offset": safe_offset,
        "items": matched[safe_offset : safe_offset + safe_limit],
    }


def get_run_figure_path(root: Path, run_id: str, filename: str) -> Path:
    """Resolve an allowed figure file inside the run snapshot's figures directory."""
    if "/" in filename or "\\" in filename or ".." in filename or not filename:
        raise StateConflictError("Invalid figure filename", code="ERR_STATE_ARTIFACT_NOT_FOUND")
    fig_path = _snap_dir(root, run_id) / "figures" / filename
    if not fig_path.is_file():
        raise StateConflictError(
            f"Figure not found: {filename}", code="ERR_STATE_ARTIFACT_NOT_FOUND"
        )
    return fig_path


def _check_dod6_clean(report_text: str, stats_rows: list[dict[str, Any]]) -> bool:
    if "显著提升" not in report_text:
        return True
    has_small_diff = any(abs(float(r["mean_diff"])) < 0.03 for r in stats_rows if "mean_diff" in r)
    return not has_small_diff


def verify_run_ac(root: Path, run_id: str) -> dict[str, Any]:
    """Verify PRD artifact completeness, manifest hashes, stats fields, and DoD-6 compliance."""
    snap = _snap_dir(root, run_id)
    missing = [rel for rel in _REQUIRED_ARTIFACTS if not (snap / rel).is_file()]
    manifest = _read_json_if_exists(snap / "manifest.json") or {}
    hashes_ok = all(
        manifest.get(k) not in (None, "", "missing")
        for k in ("corpus_sha256_8", "queries_manual_sha256_8", "config_sha256_8")
    )
    stats_e1 = _read_csv_if_exists(snap / "stats_e1.csv")
    stats_e5 = _read_csv_if_exists(snap / "stats_e5.csv")
    stats_ok = bool(stats_e1) and all(
        all(
            r.get(col) not in (None, "")
            for col in ("mean_diff", "ci_low", "ci_high", "p_value", "n", "verdict")
        )
        for r in [*stats_e1, *stats_e5]
    )
    rep_file = snap / "report.md"
    report_text = rep_file.read_text(encoding="utf-8") if rep_file.is_file() else ""
    limitations_ok = (
        "局限声明" in report_text and all(f"{i}. " in report_text for i in range(1, 6))
    )
    dod6_ok = _check_dod6_clean(report_text, [*stats_e1, *stats_e5])
    issues: list[str] = []
    if missing:
        issues.append(f"Missing artifacts: {missing}")
    if not hashes_ok:
        issues.append("Manifest missing required SHA-256 fingerprints")
    if not stats_ok:
        issues.append("Stats tables missing required interval/p-value/verdict fields")
    if not limitations_ok:
        issues.append("Report missing 5 required limitations items")
    if not dod6_ok:
        issues.append("DoD-6 phrasing check failed")
    return {
        "valid": not issues,
        "run_id": validate_run_id(run_id),
        "checks": {
            "artifacts_present": not missing,
            "manifest_hashes": hashes_ok,
            "stats_fields": stats_ok,
            "limitations_5": limitations_ok,
            "dod6_phrasing": dod6_ok,
        },
        "issues": issues,
    }

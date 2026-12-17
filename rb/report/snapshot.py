"""Atomic snapshot publisher syncing run directory outputs to top-level out/ and docs/."""

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rb.corpus.fetch import atomic_write_text


def _atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def publish_snapshot(
    run_id: str,
    snapshot_dir: Path,
    top_out_dir: Path,
    report_path: Path,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    """Sync completed run artifacts atomically to top-level out/ and update runs/index.json."""
    for name in (
        "metrics_e1.csv", "stats_e1.csv", "metrics_e2.csv",
        "slices.csv", "cost.csv", "metrics_e5.csv", "stats_e5.csv",
        "per_query.jsonl", "per_query_hits.jsonl", "config_resolved.json", "manifest.json",
    ):
        src = snapshot_dir / name
        if src.is_file():
            _atomic_copy(src, top_out_dir / name)

    svg_src = snapshot_dir / "figures/quality_latency_cost.svg"
    if svg_src.is_file():
        _atomic_copy(svg_src, top_out_dir / "figures/quality_latency_cost.svg")

    rep_src = snapshot_dir / "report.md"
    if rep_src.is_file():
        _atomic_copy(rep_src, report_path)

    now_iso = datetime.now(UTC).isoformat(timespec="seconds")
    atomic_write_text(
        top_out_dir / "baseline.json",
        json.dumps({"run_id": run_id, "published_at": now_iso}, ensure_ascii=False, indent=2)
        + "\n",
    )

    index_path = top_out_dir / "runs/index.json"
    entries: list[dict[str, Any]] = []
    if index_path.is_file():
        entries = json.loads(index_path.read_text(encoding="utf-8"))
    entries = [e for e in entries if e.get("run_id") != run_id]
    entries.insert(
        0,
        {
            "run_id": run_id,
            "status": "completed",
            "offline_mode": bool(manifest.get("offline_mode", False)),
            "config_sha256_8": manifest.get("config_sha256_8"),
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
    )
    atomic_write_text(index_path, json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
    return {"run_id": run_id, "snapshot_dir": str(snapshot_dir), "report_path": str(report_path)}

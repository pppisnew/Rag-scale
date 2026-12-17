"""Phase 2 workbench tests: diff, badcase replay, SSE, mutex/cancel, and 12-tool MCP."""

import asyncio
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from adapters.cli.main import main as cli_main
from adapters.http.app import create_app
from adapters.mcp.server import create_mcp_server
from rb.clients.cache import CacheStore, make_embed_key
from rb.clients.siliconflow import placeholder_embedding
from rb.config import load_config
from rb.services.analysis_service import (
    diff_runs,
    estimate_run,
    get_query_hits_detail,
    inspect_badcases,
)
from rb.services.run_state_service import publish_run
from tests.test_m05_e2e import _setup_mini_repo


def _parse_mcp_payload(res: object) -> dict:
    structured = getattr(res, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(res, "content", [])
    return json.loads(content[0].text)


def test_hits_jsonl_non_publish_and_explicit_publish(tmp_path: Path, capsys: object) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
            ]
        )
        == 0
    )
    run_a = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]
    hits_file = tmp_path / "out/runs" / run_a / "per_query_hits.jsonl"
    assert hits_file.is_file()
    assert len(hits_file.read_text(encoding="utf-8").splitlines()) > 0

    # Run B with --no-publish should NOT overwrite top-level baseline.json or out/manifest.json
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"),
                "--no-publish", "--json",
            ]
        )
        == 0
    )
    run_b = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]
    baseline = json.loads((tmp_path / "out/baseline.json").read_text(encoding="utf-8"))
    assert baseline["run_id"] == run_a

    # Explicit publish updates baseline.json to run_b
    pub = publish_run(tmp_path, run_b)
    assert pub["baseline_run_id"] == run_b
    baseline2 = json.loads((tmp_path / "out/baseline.json").read_text(encoding="utf-8"))
    assert baseline2["run_id"] == run_b


def test_diff_badcase_and_cache_replay_when_hits_missing(
    tmp_path: Path, capsys: object
) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
            ]
        )
        == 0
    )
    run_a = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
            ]
        )
        == 0
    )
    run_b = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]

    diff = diff_runs(tmp_path, run_a, run_b, budget=512)
    assert diff["win_tie_loss"]["wins"] == 0
    assert diff["win_tie_loss"]["losses"] == 0
    assert "#/compare?" in diff["dashboard_url"]

    bc = inspect_badcases(tmp_path, run_a, budget=512, strategy="S0")
    assert bc["total"] > 0
    assert len(bc["items"]) > 0
    qid = bc["items"][0]["qid"]

    # Simulate legacy snapshot without per_query_hits.jsonl and populate cache for replay
    snap_a = tmp_path / "out/runs" / run_a
    (snap_a / "per_query_hits.jsonl").unlink()
    cfg = load_config(cfg_path)
    cache_dir = Path("~/.cache/retrieval-bench").expanduser()
    backup_db = tmp_path / "backup_cache.sqlite"
    had_cache = (cache_dir / "cache.sqlite").is_file()
    if had_cache:
        shutil.copy2(cache_dir / "cache.sqlite", backup_db)

    # Seed an isolated cache directory and copy config pointing to it
    iso_cache = tmp_path / "iso_cache"
    store = CacheStore(iso_cache)
    chunks = json.loads((tmp_path / "data/chunks_512.json").read_text(encoding="utf-8"))
    for c in chunks:
        v = placeholder_embedding(cfg.models.embed, str(c["text"]))
        ekey = make_embed_key(cfg.models.embed, str(c["text"]))
        store.put_embedding(ekey, cfg.models.embed, v, 10)
    q_text = bc["items"][0]["query"]
    qv = placeholder_embedding(cfg.models.embed, q_text)
    store.put_embedding(make_embed_key(cfg.models.embed, q_text), cfg.models.embed, qv, 5)
    raw_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw_cfg["cache"]["dir"] = str(iso_cache)
    (snap_a / "config_resolved.json").write_text(json.dumps(raw_cfg), encoding="utf-8")

    detail = get_query_hits_detail(tmp_path, run_a, qid, budget=512)
    assert detail["source"] in {"cache_replay", "cache_replay_partial"}
    assert detail["strategies"]["S0"]["available"] is True
    assert detail["strategies"]["S1"]["available"] is True
    assert len(detail["gold_chunks"]) >= 1


def test_http_workbench_interactive_b_sse_and_mutex(tmp_path: Path) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    client = TestClient(create_app(tmp_path, readonly=False))
    assert client.get("/api/v1/health").json()["data"]["readonly"] is False

    est = client.post(
        "/api/v1/runs/estimate",
        json={"config_path": str(cfg_path), "exp": "e1", "budgets": [512], "rerank_pool": 10},
    )
    assert est.status_code == 200
    assert est.json()["data"]["budgets"] == [512]

    # Start a real sleep subprocess to verify HTTP 409 mutex and POST /cancel
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        busy_id = "20261217T000001_busy01"
        busy_dir = tmp_path / "out/runs" / busy_id
        busy_dir.mkdir(parents=True, exist_ok=True)
        (busy_dir / "state.json").write_text(
            json.dumps({"run_id": busy_id, "status": "running", "pid": sleeper.pid}),
            encoding="utf-8",
        )
        (tmp_path / "out/runs/index.json").write_text(
            json.dumps([{"run_id": busy_id, "status": "running"}]),
            encoding="utf-8",
        )
        conflict = client.post("/api/v1/runs", json={"config_path": str(cfg_path), "exp": "e1"})
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "ERR_STATE_BUSY"

        cancelled = client.post(f"/api/v1/runs/{busy_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["data"]["status"] == "cancelled"
    finally:
        if sleeper.poll() is None:
            sleeper.kill()
        sleeper.wait(timeout=5)

    # Start real async run via POST /api/v1/runs and read SSE /events
    started = client.post(
        "/api/v1/runs",
        json={"config_path": str(cfg_path), "exp": "e1", "budgets": [512], "rerank_pool": 10},
    )
    assert started.status_code == 201
    rid = started.json()["data"]["run_id"]
    with client.stream("GET", f"/api/v1/runs/{rid}/events") as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
        assert "event: state" in body
        assert "event: done" in body

    for _ in range(40):
        st = client.get(f"/api/v1/runs/{rid}/summary").json()["data"]["state"]["status"]
        if st == "completed":
            break
        time.sleep(0.1)


def test_mcp_phase2_tools_return_rich_guidance(tmp_path: Path, capsys: object) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
            ]
        )
        == 0
    )
    rid = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]
    mcp = create_mcp_server(default_root=tmp_path)

    est_env = _parse_mcp_payload(
        asyncio.run(
            mcp.call_tool("rb_estimate_run", {"config_path": str(cfg_path), "root": str(tmp_path)})
        )
    )
    assert "summary_markdown" in est_env["data"]
    assert "dashboard_url" in est_env["data"]

    bc_env = _parse_mcp_payload(
        asyncio.run(
            mcp.call_tool(
                "rb_inspect_badcase",
                {"run_id": rid, "budget": 512, "strategy": "S0", "root": str(tmp_path)},
            )
        )
    )
    assert "cause_counts" in bc_env["data"]
    assert "summary_markdown" in bc_env["data"]

    list_env = _parse_mcp_payload(
        asyncio.run(mcp.call_tool("rb_list_runs", {"root": str(tmp_path)}))
    )
    assert len(list_env["data"]["runs"]) >= 1
    assert estimate_run(tmp_path, cfg_path)["exp"] == "all"


def test_load_query_meta_prefers_formal_manual_over_m05(
    tmp_path: Path, capsys: object
) -> None:
    import hashlib

    cfg_path = _setup_mini_repo(tmp_path)
    formal_q = tmp_path / "data/queries_manual.jsonl"
    m05_q = tmp_path / "data/queries_m05.jsonl"
    formal_text = formal_q.read_text(encoding="utf-8")
    m05_text = formal_text.replace('"q1", "query": "', '"q1", "query": "LEGACY_M05 ')
    m05_q.write_text(m05_text, encoding="utf-8")

    # Run with formal manual queries; manifest records formal queries_manual_sha256_8
    assert (
        cli_main(
            [
                "run", "--config", str(cfg_path),
                "--pricing", str(tmp_path / "configs/pricing.json"),
                "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"), "--json",
            ]
        )
        == 0
    )
    rid = json.loads(capsys.readouterr().out)["data"]["run_id"]  # type: ignore[attr-defined]
    detail = get_query_hits_detail(tmp_path, rid, "q1", budget=512)
    assert not detail["query"].startswith("LEGACY_M05")
    assert (
        hashlib.sha256(formal_q.read_bytes()).hexdigest()[:8]
        != hashlib.sha256(m05_q.read_bytes()).hexdigest()[:8]
    )

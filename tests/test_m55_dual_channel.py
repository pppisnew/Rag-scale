"""M5.5 dual-channel tests: async run/status, stale PID, stdio MCP, and read-only Web UI."""

import asyncio
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from adapters.cli.main import main as cli_main
from adapters.http.app import create_app
from adapters.mcp.server import create_mcp_server
from tests.test_m05_e2e import _setup_mini_repo


def _parse_mcp_payload(res: object) -> dict:
    structured = getattr(res, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(res, "content", [])
    return json.loads(content[0].text)


def test_cli_init_idempotent_preserves_custom_config(
    tmp_path: Path, capsys: object
) -> None:
    assert cli_main(["init", "--root", str(tmp_path), "--json"]) == 0
    out1 = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert out1["schema_version"] == "1.0"
    assert out1["status"] == "ok"

    cfg_path = tmp_path / "configs/default.json"
    cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg_data["seed"] = 999
    cfg_path.write_text(json.dumps(cfg_data), encoding="utf-8")

    assert cli_main(["init", "--root", str(tmp_path), "--json"]) == 0
    out2 = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert out2["data"]["files"]["configs/default.json"] == "skipped"
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["seed"] == 999


def test_async_run_status_and_stale_detection(
    tmp_path: Path, capsys: object
) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    dotenv_missing = tmp_path / "missing.env"

    t0 = time.perf_counter()
    rc = cli_main(
        [
            "run", "--config", str(cfg_path),
            "--pricing", str(tmp_path / "configs/pricing.json"),
            "--root", str(tmp_path), "--dotenv", str(dotenv_missing),
            "--async", "--json",
        ]
    )
    elapsed = time.perf_counter() - t0
    assert rc == 0
    assert elapsed < 2.0
    env = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    run_id = env["data"]["run_id"]
    assert env["data"]["status"] == "running"

    final_status = "running"
    for _ in range(80):
        assert cli_main(["status", "--run-id", run_id, "--root", str(tmp_path), "--json"]) == 0
        st_env = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
        final_status = st_env["data"]["status"]
        if final_status == "completed":
            break
        time.sleep(0.1)
    assert final_status == "completed"

    stale_id = "20261213T000000_dead01"
    stale_dir = tmp_path / "out/runs" / stale_id
    stale_dir.mkdir(parents=True, exist_ok=True)
    (stale_dir / "state.json").write_text(
        json.dumps(
            {
                "run_id": stale_id,
                "status": "running",
                "stage": "experiments",
                "pid": 999999,
                "heartbeat_at": "2026-12-13T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    assert cli_main(["status", "--run-id", stale_id, "--root", str(tmp_path), "--json"]) == 0
    stale_env = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert stale_env["data"]["status"] == "failed_stale"
    assert stale_env["data"]["error_code"] == "ERR_STATE_STALE"

    rc_missing = cli_main(
        ["status", "--run-id", "missing_run_001", "--root", str(tmp_path), "--json"]
    )
    assert rc_missing == 5
    miss_env = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert miss_env["code"] == "ERR_STATE_RUN_NOT_FOUND"


def test_mcp_server_whitelisted_tools_and_envelopes(tmp_path: Path) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    mcp = create_mcp_server(default_root=tmp_path)
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert names == {
        "rb_doctor",
        "rb_init",
        "rb_run_step",
        "rb_start_experiment",
        "rb_get_status",
        "rb_verify_ac",
        "rb_get_summary",
    }

    doc_res = _parse_mcp_payload(
        asyncio.run(
            mcp.call_tool("rb_doctor", {"config_path": str(cfg_path), "root": str(tmp_path)})
        )
    )
    assert doc_res["schema_version"] == "1.0"
    assert doc_res["status"] == "ok"

    bad_step = _parse_mcp_payload(
        asyncio.run(mcp.call_tool("rb_run_step", {"step": "rm_rf", "root": str(tmp_path)}))
    )
    assert bad_step["status"] == "error"
    assert bad_step["code"] == "ERR_CONFIG_INVALID"

    rep_res = _parse_mcp_payload(
        asyncio.run(
            mcp.call_tool(
                "rb_run_step",
                {"step": "report", "config_path": str(cfg_path), "root": str(tmp_path)},
            )
        )
    )
    assert rep_res["status"] == "ok"
    run_id = rep_res["data"]["run_id"]

    ac_res = _parse_mcp_payload(
        asyncio.run(mcp.call_tool("rb_verify_ac", {"run_id": run_id, "root": str(tmp_path)}))
    )
    assert ac_res["data"]["valid"] is True

    sum_res = _parse_mcp_payload(
        asyncio.run(mcp.call_tool("rb_get_summary", {"run_id": run_id, "root": str(tmp_path)}))
    )
    assert sum_res["data"]["run_id"] == run_id
    assert len(sum_res["data"]["e1_k10"]) > 0


def test_http_read_only_dashboard_and_api_contract(tmp_path: Path) -> None:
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

    client = TestClient(create_app(tmp_path))
    html = client.get("/")
    assert html.status_code == 200
    assert "retrieval-bench 只读决策看板" in html.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/v1/health").json()["status"] == "ok"

    runs_body = client.get("/api/v1/runs").json()
    run_id = runs_body["data"]["runs"][0]["run_id"]
    assert client.get(f"/api/v1/runs/{run_id}/summary").status_code == 200
    assert client.get(f"/api/v1/runs/{run_id}/metrics").status_code == 200
    assert client.get(f"/api/v1/runs/{run_id}/stats").status_code == 200
    assert client.get(f"/api/v1/runs/{run_id}/slices").status_code == 200
    assert client.get(f"/api/v1/runs/{run_id}/cost").status_code == 200

    q_res = client.get(f"/api/v1/runs/{run_id}/queries", params={"strategy": "S0", "limit": 5})
    assert q_res.status_code == 200
    assert q_res.json()["data"]["total"] >= 1

    fig_res = client.get(f"/api/v1/runs/{run_id}/figures/quality_latency_cost.svg")
    assert fig_res.status_code == 200
    assert "image/svg+xml" in fig_res.headers["content-type"]

    # Read-only guarantee & unknown run error handling
    assert client.post("/api/v1/runs").status_code == 405
    assert client.get("/api/v1/runs/no_such_run/summary").status_code == 404

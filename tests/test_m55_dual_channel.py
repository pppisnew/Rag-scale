"""M5.5 dual-channel tests: async run/status, stale PID, stdio MCP, and read-only Web UI."""

import asyncio
import csv
import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from adapters.cli.main import main as cli_main
from adapters.http.app import create_app
from adapters.mcp.server import create_mcp_server
from rb.report.svg_chart import render_bubble_svg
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
    assert len(names) == 12
    assert {
        "rb_doctor",
        "rb_init",
        "rb_run_step",
        "rb_start_experiment",
        "rb_get_status",
        "rb_verify_ac",
        "rb_get_summary",
        "rb_list_runs",
        "rb_diff_runs",
        "rb_inspect_badcase",
        "rb_estimate_run",
        "rb_cancel_run",
    }.issubset(names)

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

    client = TestClient(create_app(tmp_path, readonly=True))
    html = client.get("/")
    assert html.status_code == 200
    assert "retrieval-bench" in html.text
    assert client.get("/api/v1/health").json()["data"]["readonly"] is True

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


def test_mcp_real_stdio_subprocess_handshake(tmp_path: Path) -> None:
    cfg_path = _setup_mini_repo(tmp_path)

    async def _run_handshake() -> tuple[set[str], dict]:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "adapters.mcp.server"],
            cwd=str(Path(__file__).resolve().parent.parent),
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_res = await session.list_tools()
                names = {t.name for t in tools_res.tools}
                call_res = await session.call_tool(
                    "rb_doctor",
                    {"config_path": str(cfg_path), "root": str(tmp_path)},
                )
                return names, _parse_mcp_payload(call_res)

    tool_names, doc_env = asyncio.run(_run_handshake())
    assert len(tool_names) == 12
    assert "rb_diff_runs" in tool_names
    assert doc_env["schema_version"] == "1.0"
    assert doc_env["status"] == "ok"


def test_cli_run_exp_filter_and_invalid_exp(tmp_path: Path, capsys: object) -> None:
    cfg_path = _setup_mini_repo(tmp_path)
    rc_bad = cli_main(
        [
            "run", "--config", str(cfg_path), "--pricing", str(tmp_path / "configs/pricing.json"),
            "--root", str(tmp_path), "--exp", "invalid_exp", "--json",
        ]
    )
    assert rc_bad == 2
    bad_env = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert bad_env["code"] == "ERR_CONFIG_INVALID"

    rc_e1 = cli_main(
        [
            "run", "--config", str(cfg_path), "--pricing", str(tmp_path / "configs/pricing.json"),
            "--root", str(tmp_path), "--dotenv", str(tmp_path / "missing.env"),
            "--exp", "e1", "--json",
        ]
    )
    assert rc_e1 == 0
    _ = capsys.readouterr()  # type: ignore[attr-defined]
    e1_rows = list(csv.DictReader((tmp_path / "out/metrics_e1.csv").open(encoding="utf-8")))
    e2_rows = list(csv.DictReader((tmp_path / "out/metrics_e2.csv").open(encoding="utf-8")))
    assert len(e1_rows) > 0
    assert len(e2_rows) == 0
    assert not (tmp_path / "out/metrics_e5.csv").exists()


def test_bubble_svg_includes_e2_extra_pools_without_pareto_line(tmp_path: Path) -> None:
    e1 = [
        {
            "strategy": "S0", "chunk_budget": 512, "k": 10,
            "ndcg": "0.53", "e2e_p95_ms": "0.7", "theory_cost_per_1k": "0.0",
        },
        {
            "strategy": "S3", "chunk_budget": 512, "k": 10,
            "ndcg": "0.70", "e2e_p95_ms": "1316.0", "theory_cost_per_1k": "0.2874",
        },
    ]
    e2 = [
        {
            "rerank_pool": 10, "chunk_budget": 512,
            "ndcg@10": "0.683", "e2e_p95_ms": "1036.0", "theory_cost_per_1k": "0.1506",
        },
        {
            "rerank_pool": 20, "chunk_budget": 512,
            "ndcg@10": "0.700", "e2e_p95_ms": "1316.0", "theory_cost_per_1k": "0.2874",
        },
        {
            "rerank_pool": 50, "chunk_budget": 512,
            "ndcg@10": "0.708", "e2e_p95_ms": "2394.0", "theory_cost_per_1k": "0.6800",
        },
    ]
    svg = render_bubble_svg(
        e1, tmp_path / "chart.svg", metrics_e2=e2, default_rerank_pool=20
    )
    assert "S3-512-P10" in svg
    assert "S3-512-P50" in svg
    assert "S3-512-P20" not in svg
    assert "<polyline" not in svg
    assert "<path" not in svg

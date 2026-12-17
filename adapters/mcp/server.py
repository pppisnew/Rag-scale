"""stdio MCP Server exposing 12 whitelisted tools backed by rb.services."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from adapters.cli.envelope import build_envelope, new_trace_id
from rb.errors import RBError
from rb.services.analysis_service import (
    diff_runs,
    estimate_run,
    get_query_hits_detail,
    inspect_badcases,
)
from rb.services.doctor_service import run_doctor
from rb.services.init_service import run_init
from rb.services.pipeline_service import (
    run_chunk,
    run_clean,
    run_fetch,
    run_pipeline,
    run_verify,
    run_verify_chunks,
    run_verify_corpus,
    run_verify_synthetic,
)
from rb.services.query_service import get_run_summary, list_runs, verify_run_ac
from rb.services.run_state_service import cancel_run, get_run_status, start_async_run

_ALLOWED_STEPS = {"fetch", "clean", "chunk", "verify", "report"}


def _resolve_root(default_root: Path, root: str) -> Path:
    return Path(root).resolve() if root else default_root.resolve()


def _resolve_under(base: Path, raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base / p)


def _safe_call(fn: Callable[[], tuple[dict[str, Any], list[str], str]]) -> dict[str, Any]:
    tid = new_trace_id()
    try:
        data, warnings, code = fn()
        return build_envelope(status="ok", code=code, data=data, warnings=warnings, trace_id=tid)
    except RBError as exc:
        return build_envelope(
            status="error", code=exc.code,
            data={"message": exc.message, "details": exc.details}, trace_id=tid,
        )


def _execute_step(step: str, base: Path, cfg_path: Path) -> tuple[dict[str, Any], list[str], str]:
    if step == "fetch":
        return run_fetch(cfg_path, base / "data/sources.txt", root=base, resume=True), [], "OK"
    if step == "clean":
        return run_clean(cfg_path, root=base), [], "OK"
    if step == "chunk":
        return run_chunk(cfg_path, root=base), [], "OK"
    if step == "verify":
        data = {
            "corpus": run_verify_corpus(cfg_path, root=base),
            "chunks": run_verify_chunks(cfg_path, root=base),
            "manual": run_verify(cfg_path, root=base, strict_manual=True),
            "synthetic": run_verify_synthetic(cfg_path, root=base),
        }
        return data, [], "OK"
    if step == "report":
        return run_pipeline(cfg_path, base / "configs/pricing.json", root=base)
    return {
        "message": f"Unsupported step '{step}', allowed: {sorted(_ALLOWED_STEPS)}"
    }, [], "ERR_CONFIG_INVALID"


def _parse_budgets(budgets_csv: str) -> list[int] | None:
    if not budgets_csv.strip():
        return None
    return [int(x.strip()) for x in budgets_csv.split(",") if x.strip()]


def _register_core_tools(mcp: MCPServer, default_root: Path) -> None:
    @mcp.tool()
    def rb_doctor(
        config_path: str = "configs/default.json", probe: bool = False, root: str = ""
    ) -> dict[str, Any]:
        """Run non-destructive environment, package, and credential diagnostics."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: run_doctor(_resolve_under(base, config_path), probe=probe))

    @mcp.tool()
    def rb_init(root: str = "") -> dict[str, Any]:
        """Idempotently initialize workspace directories and config templates."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: (run_init(base), [], "OK"))

    @mcp.tool()
    def rb_run_step(
        step: str, config_path: str = "configs/default.json", root: str = ""
    ) -> dict[str, Any]:
        """Run one whitelisted synchronous step: fetch, clean, chunk, verify, or report."""
        base = _resolve_root(default_root, root)
        cfg = _resolve_under(base, config_path)
        if step not in _ALLOWED_STEPS:
            return build_envelope(
                status="error", code="ERR_CONFIG_INVALID",
                data={"message": f"Invalid step '{step}', allowed: {sorted(_ALLOWED_STEPS)}"},
            )
        return _safe_call(lambda: _execute_step(step, base, cfg))


def _register_run_tools(mcp: MCPServer, default_root: Path) -> None:
    @mcp.tool()
    def rb_start_experiment(
        config_path: str = "configs/default.json",
        pricing_path: str = "configs/pricing.json",
        root: str = "",
        fresh_latency: bool = False,
        exp: str = "all",
        budgets: str = "",
        rerank_pool: int = 0,
        publish_top: bool = False,
    ) -> dict[str, Any]:
        """Start benchmark execution asynchronously and return run_id + dashboard_url."""
        base = _resolve_root(default_root, root)
        cfg, pricing = _resolve_under(base, config_path), _resolve_under(base, pricing_path)
        ov = {"budgets": _parse_budgets(budgets), "rerank_pool": rerank_pool or None}

        def _go() -> tuple[dict[str, Any], list[str], str]:
            st = start_async_run(
                cfg, pricing, root=base, fresh_latency=fresh_latency,
                exp=exp, overrides=ov, publish_top=publish_top,
            )
            rid = st["run_id"]
            st["summary_markdown"] = (
                f"已启动异步实验 `{rid}`（`exp={exp}`，publish_top=`{publish_top}`）。"
            )
            st["next_actions"] = [f"调用 rb_get_status(run_id='{rid}') 轮询进度"]
            st["dashboard_url"] = f"http://127.0.0.1:8765/#/runs?run={rid}"
            return st, [], "OK"

        return _safe_call(_go)

    @mcp.tool()
    def rb_get_status(run_id: str, root: str = "") -> dict[str, Any]:
        """Query async run state, heartbeat, progress, and stale PID detection."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: (get_run_status(base, run_id), [], "OK"))

    @mcp.tool()
    def rb_verify_ac(run_id: str, root: str = "") -> dict[str, Any]:
        """Verify snapshot completeness, manifest SHA-256 hashes, stats fields, and DoD-6."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: (verify_run_ac(base, run_id), [], "OK"))

    @mcp.tool()
    def rb_get_summary(run_id: str, root: str = "") -> dict[str, Any]:
        """Read headline E1/E2/E5 metrics, paired bootstrap stats, and manifest for a run_id."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: (get_run_summary(base, run_id), [], "OK"))


def _register_analysis_tools(mcp: MCPServer, default_root: Path) -> None:
    @mcp.tool()
    def rb_list_runs(root: str = "") -> dict[str, Any]:
        """List all historical snapshots with baseline tag, status, and dashboard links."""
        base = _resolve_root(default_root, root)

        def _go() -> tuple[dict[str, Any], list[str], str]:
            runs = list_runs(base)
            md = f"共 `{len(runs)}` 次运行记录。"
            if runs:
                md += f" 最新：`{runs[0]['run_id']}`（status=`{runs[0]['status']}`）。"
            return {
                "runs": runs, "summary_markdown": md,
                "next_actions": ["调用 rb_get_summary 或 rb_diff_runs 对比任意两次运行"],
                "dashboard_url": "http://127.0.0.1:8765/#/runs",
            }, [], "OK"

        return _safe_call(_go)

    @mcp.tool()
    def rb_diff_runs(
        run_a: str, run_b: str, budget: int = 512, k: int = 10, root: str = ""
    ) -> dict[str, Any]:
        """Compare two run snapshots across E1 metrics, manifest diff, and per-query deltas."""
        base = _resolve_root(default_root, root)
        return _safe_call(lambda: (diff_runs(base, run_a, run_b, budget=budget, k=k), [], "OK"))

    @mcp.tool()
    def rb_inspect_badcase(
        run_id: str, qid: str = "", budget: int = 512, strategy: str = "S3",
        root_cause: str = "", limit: int = 15, root: str = "",
    ) -> dict[str, Any]:
        """Inspect worst queries with root-cause tags, or drill down Top-10 hits for one qid."""
        base = _resolve_root(default_root, root)
        if qid:
            return _safe_call(
                lambda: (get_query_hits_detail(base, run_id, qid, budget=budget), [], "OK")
            )
        return _safe_call(
            lambda: (
                inspect_badcases(
                    base, run_id, budget=budget, strategy=strategy,
                    root_cause=root_cause or None, limit=limit,
                ),
                [],
                "OK",
            )
        )


def _register_control_tools(mcp: MCPServer, default_root: Path) -> None:
    @mcp.tool()
    def rb_estimate_run(
        config_path: str = "configs/default.json", exp: str = "all",
        budgets: str = "", rerank_pool: int = 0, fresh_latency: bool = False, root: str = "",
    ) -> dict[str, Any]:
        """Estimate cache hits, remaining API calls, and theoretical CNY cost before starting."""
        base = _resolve_root(default_root, root)
        cfg = _resolve_under(base, config_path)
        ov = {"budgets": _parse_budgets(budgets), "rerank_pool": rerank_pool or None}
        return _safe_call(
            lambda: (
                estimate_run(base, cfg, exp=exp, overrides=ov, fresh_latency=fresh_latency),
                [],
                "OK",
            )
        )

    @mcp.tool()
    def rb_cancel_run(run_id: str, root: str = "") -> dict[str, Any]:
        """Cancel a currently running async experiment worker."""
        base = _resolve_root(default_root, root)

        def _go() -> tuple[dict[str, Any], list[str], str]:
            st = cancel_run(base, run_id)
            st["summary_markdown"] = f"已中止运行 `{run_id}`（status=`cancelled`）。"
            st["next_actions"] = ["确认需要重跑时可调用 rb_start_experiment 命中缓存续跑"]
            st["dashboard_url"] = f"http://127.0.0.1:8765/#/runs?run={run_id}"
            return st, [], "OK"

        return _safe_call(_go)


def create_mcp_server(default_root: Path = Path(".")) -> MCPServer:
    """Build the stdio MCP server with 12 whitelisted retrieval-bench tools."""
    mcp = MCPServer("retrieval-bench")
    _register_core_tools(mcp, default_root)
    _register_run_tools(mcp, default_root)
    _register_analysis_tools(mcp, default_root)
    _register_control_tools(mcp, default_root)
    return mcp


def main() -> int:
    """Run retrieval-bench stdio MCP server."""
    create_mcp_server().run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

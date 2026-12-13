"""stdio MCP Server exposing 7 whitelisted tools backed by rb.services."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from adapters.cli.envelope import build_envelope, new_trace_id
from rb.errors import RBError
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
from rb.services.query_service import get_run_summary, verify_run_ac
from rb.services.run_state_service import get_run_status, start_async_run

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
    ) -> dict[str, Any]:
        """Start benchmark execution asynchronously (all|e1|e2|e4|e5) and return run_id."""
        base = _resolve_root(default_root, root)
        cfg, pricing = _resolve_under(base, config_path), _resolve_under(base, pricing_path)
        return _safe_call(
            lambda: (
                start_async_run(
                    cfg, pricing, root=base, fresh_latency=fresh_latency, exp=exp
                ),
                [],
                "OK",
            )
        )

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


def create_mcp_server(default_root: Path = Path(".")) -> MCPServer:
    """Build the stdio MCP server with 7 whitelisted retrieval-bench tools."""
    mcp = MCPServer("retrieval-bench")
    _register_core_tools(mcp, default_root)
    _register_run_tools(mcp, default_root)
    return mcp


def main() -> int:
    """Run retrieval-bench stdio MCP server."""
    create_mcp_server().run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

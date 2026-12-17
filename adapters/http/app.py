"""FastAPI HTTP server exposing Phase 2 workbench APIs, SSE logs, and static assets."""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from adapters.cli.envelope import build_envelope
from rb.errors import RBError
from rb.services.analysis_service import (
    diff_runs,
    estimate_run,
    get_query_hits_detail,
    inspect_badcases,
    list_configs,
)
from rb.services.qa_service import create_qa, delete_qa, list_qa, update_qa
from rb.services.query_service import (
    get_run_cost,
    get_run_figure_path,
    get_run_metrics,
    get_run_queries,
    get_run_slices,
    get_run_stats,
    get_run_summary,
    list_runs,
)
from rb.services.run_state_service import (
    cancel_run,
    get_baseline_run_id,
    get_run_status,
    publish_run,
    read_trace_lines,
    start_async_run,
    validate_run_id,
)

_WEB_ROOT = Path(__file__).resolve().parent.parent / "web"
_DIST_DIR = _WEB_ROOT / "dist"


class RunRequest(BaseModel):
    """Request payload for estimating or starting an async experiment run."""

    config_path: str = "configs/default.json"
    exp: str = "all"
    budgets: list[int] | None = None
    rerank_pool: int | None = None
    fresh_latency: bool = False


class QaPayload(BaseModel):
    """Request payload for creating or updating a QA documentation entry."""

    question: str
    answer: str
    category: str = ""


def _ok(data: dict[str, Any]) -> dict[str, Any]:
    return build_envelope(status="ok", code="OK", data=data)


def _register_core_read_routes(app: FastAPI, base: Path, readonly: bool) -> None:
    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        return _ok(
            {
                "service": "retrieval-bench",
                "tier": "read-only-mvp-a" if readonly else "interactive-b",
                "readonly": readonly,
                "baseline_run_id": get_baseline_run_id(base),
            }
        )

    @app.get("/api/v1/configs")
    def configs() -> dict[str, Any]:
        return _ok({"configs": list_configs(base)})

    @app.get("/api/v1/runs")
    def runs() -> dict[str, Any]:
        return _ok({"runs": list_runs(base), "baseline_run_id": get_baseline_run_id(base)})

    @app.get("/api/v1/runs/{run_id}/summary")
    def summary(run_id: str) -> dict[str, Any]:
        return _ok(get_run_summary(base, run_id))

    @app.get("/api/v1/runs/{run_id}/metrics")
    def metrics(run_id: str) -> dict[str, Any]:
        return _ok(get_run_metrics(base, run_id))

    @app.get("/api/v1/runs/{run_id}/stats")
    def stats(run_id: str) -> dict[str, Any]:
        return _ok(get_run_stats(base, run_id))

    @app.get("/api/v1/runs/{run_id}/slices")
    def slices(run_id: str) -> dict[str, Any]:
        return _ok({"slices": get_run_slices(base, run_id)})

    @app.get("/api/v1/runs/{run_id}/cost")
    def cost(run_id: str) -> dict[str, Any]:
        return _ok({"cost": get_run_cost(base, run_id)})


def _register_analysis_routes(app: FastAPI, base: Path) -> None:
    @app.get("/api/v1/diff")
    def diff(a: str, b: str, budget: int = 512, k: int = 10) -> dict[str, Any]:
        return _ok(diff_runs(base, a, b, budget=budget, k=k))

    @app.get("/api/v1/runs/{run_id}/badcases")
    def badcases(
        run_id: str,
        budget: int = 512,
        strategy: str = "S3",
        root_cause: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        data = inspect_badcases(
            base, run_id, budget=budget, strategy=strategy,
            root_cause=root_cause, limit=limit, offset=offset,
        )
        return _ok(data)

    @app.get("/api/v1/runs/{run_id}/queries/{qid}/hits")
    def query_hits(run_id: str, qid: str, budget: int = 512) -> dict[str, Any]:
        return _ok(get_query_hits_detail(base, run_id, qid, budget=budget))

    @app.get("/api/v1/runs/{run_id}/queries")
    def queries(
        run_id: str,
        strategy: str | None = None,
        chunk_budget: int | None = None,
        category: str | None = None,
        lang: str | None = None,
        style: str | None = None,
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return _ok(
            get_run_queries(
                base, run_id, strategy=strategy, chunk_budget=chunk_budget,
                category=category, lang=lang, style=style, limit=limit, offset=offset,
            )
        )

    @app.get("/api/v1/runs/{run_id}/figures/{filename}")
    def figure(run_id: str, filename: str) -> FileResponse:
        fig_path = get_run_figure_path(base, run_id, filename)
        media = "image/svg+xml" if fig_path.suffix == ".svg" else "application/octet-stream"
        return FileResponse(fig_path, media_type=media)


def _format_sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _register_sse_route(app: FastAPI, base: Path) -> None:
    @app.get("/api/v1/runs/{run_id}/events")
    async def run_events(run_id: str) -> StreamingResponse:
        rid = validate_run_id(run_id)
        get_run_status(base, rid)
        snap_dir = base / "out/runs" / rid

        async def _stream() -> AsyncGenerator[str, None]:
            trace_offset = 0
            last_state_json = ""
            while True:
                st = get_run_status(base, rid)
                cur_json = json.dumps(st, sort_keys=True)
                if cur_json != last_state_json:
                    yield _format_sse("state", st)
                    last_state_json = cur_json
                new_lines = read_trace_lines(snap_dir, trace_offset)
                for ev in new_lines:
                    yield _format_sse("trace", ev)
                trace_offset += len(new_lines)
                if st.get("status") not in {"pending", "running"}:
                    yield _format_sse("done", {"run_id": rid, "status": st.get("status")})
                    break
                await asyncio.sleep(0.5)

        return StreamingResponse(_stream(), media_type="text/event-stream")


def _register_write_routes(app: FastAPI, base: Path) -> None:
    @app.post("/api/v1/runs/estimate")
    def estimate(req: RunRequest) -> dict[str, Any]:
        overrides = {"budgets": req.budgets, "rerank_pool": req.rerank_pool}
        data = estimate_run(
            base, Path(req.config_path), exp=req.exp,
            overrides=overrides, fresh_latency=req.fresh_latency,
        )
        return _ok(data)

    @app.post("/api/v1/runs", status_code=201)
    def start_run(req: RunRequest) -> dict[str, Any]:
        overrides = {"budgets": req.budgets, "rerank_pool": req.rerank_pool}
        state = start_async_run(
            Path(req.config_path), base / "configs/pricing.json", root=base,
            fresh_latency=req.fresh_latency, exp=req.exp,
            overrides=overrides, publish_top=False,
        )
        return _ok(state)

    @app.post("/api/v1/runs/{run_id}/cancel")
    def cancel(run_id: str) -> dict[str, Any]:
        return _ok(cancel_run(base, run_id))

    @app.post("/api/v1/runs/{run_id}/publish")
    def publish(run_id: str) -> dict[str, Any]:
        return _ok(publish_run(base, run_id))


def _register_qa_routes(app: FastAPI, base: Path, readonly: bool) -> None:
    @app.get("/api/v1/qa")
    def get_qa_list() -> dict[str, Any]:
        return _ok(list_qa(base))

    if readonly:
        return

    @app.post("/api/v1/qa", status_code=201)
    def post_qa(req: QaPayload) -> dict[str, Any]:
        item = create_qa(base, question=req.question, answer=req.answer, category=req.category)
        return _ok({"item": item})

    @app.put("/api/v1/qa/{qa_id}")
    def put_qa(qa_id: str, req: QaPayload) -> dict[str, Any]:
        item = update_qa(
            base, qa_id, question=req.question, answer=req.answer, category=req.category
        )
        return _ok({"item": item})

    @app.delete("/api/v1/qa/{qa_id}")
    def remove_qa(qa_id: str) -> dict[str, Any]:
        return _ok(delete_qa(base, qa_id))


def _register_web_routes(app: FastAPI) -> None:
    static_root = _DIST_DIR if (_DIST_DIR / "index.html").is_file() else _WEB_ROOT
    if not static_root.is_dir():
        return
    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
    app.mount("/static", StaticFiles(directory=str(static_root)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_root / "index.html")


def create_app(root: Path = Path("."), *, readonly: bool = False) -> FastAPI:
    """Create the Phase 2 FastAPI app backed by immutable run snapshots."""
    base = root.resolve()
    app = FastAPI(title="retrieval-bench Workbench", version="2.0")

    @app.exception_handler(RBError)
    def handle_rb_error(_req: Request, exc: RBError) -> JSONResponse:
        status_code = 409 if exc.code in {"ERR_STATE_BUSY", "ERR_STATE_NOT_RUNNING"} else (
            404 if exc.code.startswith("ERR_STATE_") else 400
        )
        env = build_envelope(
            status="error", code=exc.code,
            data={"message": exc.message, "details": exc.details},
        )
        return JSONResponse(status_code=status_code, content=env)

    _register_core_read_routes(app, base, readonly)
    _register_analysis_routes(app, base)
    _register_sse_route(app, base)
    if not readonly:
        _register_write_routes(app, base)
    _register_qa_routes(app, base, readonly)
    _register_web_routes(app)
    return app


def serve_dashboard(
    root: Path, *, host: str = "127.0.0.1", port: int = 8765, readonly: bool = False
) -> None:
    """Start uvicorn serving the Phase 2 dashboard."""
    if host not in {"127.0.0.1", "localhost", "::1"} and not readonly:
        sys.stderr.write(
            "[WARN] Binding interactive workbench to non-loopback host; "
            "consider passing --readonly.\n"
        )
    uvicorn.run(create_app(root, readonly=readonly), host=host, port=port)

"""FastAPI read-only HTTP server exposing run snapshots and static dashboard assets."""

from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from adapters.cli.envelope import build_envelope
from rb.errors import RBError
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

_WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def _ok(data: dict[str, Any]) -> dict[str, Any]:
    return build_envelope(status="ok", code="OK", data=data)


def _register_api_routes(app: FastAPI, base: Path) -> None:
    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        return _ok({"service": "retrieval-bench", "tier": "read-only-mvp-a"})

    @app.get("/api/v1/runs")
    def runs() -> dict[str, Any]:
        return _ok({"runs": list_runs(base)})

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
        data = get_run_queries(
            base, run_id, strategy=strategy, chunk_budget=chunk_budget,
            category=category, lang=lang, style=style, limit=limit, offset=offset,
        )
        return _ok(data)

    @app.get("/api/v1/runs/{run_id}/figures/{filename}")
    def figure(run_id: str, filename: str) -> FileResponse:
        fig_path = get_run_figure_path(base, run_id, filename)
        media = "image/svg+xml" if fig_path.suffix == ".svg" else "application/octet-stream"
        return FileResponse(fig_path, media_type=media)


def create_app(root: Path = Path(".")) -> FastAPI:
    """Create the read-only FastAPI app backed by immutable run snapshots."""
    base = root.resolve()
    app = FastAPI(title="retrieval-bench Read-Only Dashboard", version="1.0")

    @app.exception_handler(RBError)
    def handle_rb_error(_req: Request, exc: RBError) -> JSONResponse:
        status_code = 404 if exc.code.startswith("ERR_STATE_") else 400
        env = build_envelope(
            status="error",
            code=exc.code,
            data={"message": exc.message, "details": exc.details},
        )
        return JSONResponse(status_code=status_code, content=env)

    _register_api_routes(app, base)
    if _WEB_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_WEB_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(_WEB_DIR / "index.html")

    return app


def serve_dashboard(root: Path, *, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Start uvicorn serving the read-only dashboard on loopback."""
    uvicorn.run(create_app(root), host=host, port=port)

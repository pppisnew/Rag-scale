"""Zero-side-effect environment diagnostics and optional live API probes."""

import importlib.metadata
import importlib.util
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from rb.clients.cache import CacheStore
from rb.clients.deepseek import DeepSeekClient
from rb.clients.siliconflow import SiliconFlowClient
from rb.config import AppConfig, EnvSettings, load_config, load_env_settings
from rb.errors import RBError

_CHECKED_PACKAGES = (
    "numpy",
    "jieba",
    "tiktoken",
    "httpx",
    "fastapi",
    "uvicorn",
    "mcp",
    "pytest",
    "ruff",
)


def _package_status() -> dict[str, dict[str, Any]]:
    status: dict[str, dict[str, Any]] = {}
    for pkg in _CHECKED_PACKAGES:
        available = importlib.util.find_spec(pkg) is not None
        version: str | None = None
        if available:
            try:
                version = importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                version = "unknown"
        status[pkg] = {"installed": available, "version": version}
    return status


def _probe_siliconflow(cfg: AppConfig, env: EnvSettings, cache: CacheStore) -> dict[str, Any]:
    if not env.siliconflow_api_key:
        return {
            "embed": {"status": "skipped", "reason": "SILICONFLOW_API_KEY unset"},
            "rerank": {"status": "skipped", "reason": "SILICONFLOW_API_KEY unset"},
        }
    client = SiliconFlowClient(
        env.siliconflow_api_key, env.siliconflow_base_url, cfg.models, cfg.retry, cache
    )
    out: dict[str, Any] = {}
    t0 = time.perf_counter()
    try:
        emb = client.embed(["retrieval bench connectivity check"], bypass_cache=True)
        out["embed"] = {
            "status": "ok",
            "model": cfg.models.embed,
            "dim": int(emb.vectors.shape[1]),
            "is_placeholder": emb.is_placeholder,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except RBError as exc:
        out["embed"] = {"status": "error", "code": exc.code, "message": exc.message}

    t1 = time.perf_counter()
    try:
        rr = client.rerank(
            "chunk budget size",
            [("probe#0001", "chunk budget is 512 tokens"), ("probe#0002", "unrelated apple pie")],
            bypass_cache=True,
        )
        out["rerank"] = {
            "status": "ok" if rr.available else "skipped",
            "model": cfg.models.rerank,
            "scores": [round(s, 6) for s in rr.scores],
            "latency_ms": round((time.perf_counter() - t1) * 1000, 2),
        }
    except RBError as exc:
        out["rerank"] = {"status": "error", "code": exc.code, "message": exc.message}
    return out


def _probe_deepseek(cfg: AppConfig, env: EnvSettings) -> dict[str, Any]:
    if not env.deepseek_api_key:
        return {"status": "skipped", "reason": "DEEPSEEK_API_KEY unset"}
    client = DeepSeekClient(
        env.deepseek_api_key,
        env.deepseek_base_url,
        cfg.models.generate,
        cfg.models.timeout_s,
        cfg.retry,
    )
    t0 = time.perf_counter()
    try:
        res = client.chat("Reply with OK only.", "Ping", temperature=0.0, max_tokens=8)
        return {
            "status": "ok",
            "model": cfg.models.generate,
            "reply": res.content,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except RBError as exc:
        return {"status": "error", "code": exc.code, "message": exc.message}


def run_doctor(
    config_path: Path,
    *,
    dotenv_path: Path | None = None,
    probe: bool = False,
) -> tuple[dict[str, Any], list[str], str]:
    """Run non-destructive environment diagnostics and optional live model probes."""
    env = load_env_settings(dotenv_path)
    cfg = load_config(config_path, env=env)
    disk = shutil.disk_usage(config_path.parent if config_path.parent.exists() else Path("."))
    warnings: list[str] = []
    if not env.siliconflow_api_key:
        warnings.append("SILICONFLOW_API_KEY is unset; S1 uses offline hash placeholder, S3 is N/A")
    if not env.deepseek_api_key:
        warnings.append("DEEPSEEK_API_KEY is unset; synthetic query generation (FR-D5) unavailable")

    data: dict[str, Any] = {
        "python_version": platform.python_version(),
        "python_meets_312": sys.version_info >= (3, 12),
        "os": platform.platform(),
        "arch": platform.machine(),
        "free_disk_gb": round(disk.free / (1024**3), 2),
        "config_valid": True,
        "config_path": str(config_path),
        "active_models": {
            "embed": cfg.models.embed,
            "rerank": cfg.models.rerank,
            "generate": cfg.models.generate,
        },
        "packages": _package_status(),
        "credentials": env.redacted_dict(),
    }
    code = "OK" if env.siliconflow_api_key else "OK_OFFLINE_FALLBACK"
    if probe:
        cache = CacheStore(env.cache_dir) if cfg.cache.enabled else None
        assert cache is not None or not cfg.cache.enabled
        sf_probe = _probe_siliconflow(
            cfg, env, cache or CacheStore(env.cache_dir)
        )
        ds_probe = _probe_deepseek(cfg, env)
        data["probes"] = {**sf_probe, "deepseek": ds_probe}
        probe_statuses = [
            sf_probe["embed"]["status"],
            sf_probe["rerank"]["status"],
            ds_probe["status"],
        ]
        data["probe_all_ok"] = all(s == "ok" for s in probe_statuses)
        if not data["probe_all_ok"]:
            code = "ERR_API_PROBE_FAILED"
    return data, warnings, code

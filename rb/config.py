"""Strict configuration loading and isolated environment variable access."""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rb.errors import ConfigError

DEFAULT_SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_CACHE_DIR = "~/.cache/retrieval-bench"


@dataclass(frozen=True)
class EnvSettings:
    """Environment secrets and runtime overrides loaded solely by config.py."""

    siliconflow_api_key: str | None
    siliconflow_base_url: str
    deepseek_api_key: str | None
    deepseek_base_url: str
    embed_model: str | None
    rerank_model: str | None
    generate_model: str | None
    cache_dir: Path

    def redacted_dict(self) -> dict[str, Any]:
        """Return non-sensitive credential presence and masked previews."""
        return {
            "siliconflow_api_key_set": bool(self.siliconflow_api_key),
            "siliconflow_api_key_mask": _mask_secret(self.siliconflow_api_key),
            "siliconflow_base_url": self.siliconflow_base_url,
            "deepseek_api_key_set": bool(self.deepseek_api_key),
            "deepseek_api_key_mask": _mask_secret(self.deepseek_api_key),
            "deepseek_base_url": self.deepseek_base_url,
            "embed_model": self.embed_model,
            "rerank_model": self.rerank_model,
            "generate_model": self.generate_model,
            "cache_dir": str(self.cache_dir),
        }


@dataclass(frozen=True)
class CorpusConfig:
    path: str
    max_docs: int
    max_chars: int


@dataclass(frozen=True)
class ChunkConfig:
    budgets: tuple[int, ...]
    overlap_ratio: float
    min_tokens: int


@dataclass(frozen=True)
class QueriesConfig:
    manual: str
    synthetic: str


@dataclass(frozen=True)
class StrategiesConfig:
    enabled: tuple[str, ...]
    k: tuple[int, ...]
    recall_k: int
    rrf_k: int
    rerank_pool: int


@dataclass(frozen=True)
class ModelsConfig:
    embed: str
    rerank: str
    generate: str
    batch_size: int
    timeout_s: float


@dataclass(frozen=True)
class RetryConfig:
    max_attempts: int
    backoff_s: tuple[float, ...]
    retry_on: tuple[int, ...]


@dataclass(frozen=True)
class E1Config:
    queries: str
    budgets: tuple[int, ...]


@dataclass(frozen=True)
class E2Config:
    queries: str
    budget: int
    pools: tuple[int, ...]


@dataclass(frozen=True)
class E4Config:
    slice_by: tuple[str, ...]


@dataclass(frozen=True)
class E5Config:
    queries: str
    budget: int


@dataclass(frozen=True)
class ExperimentsConfig:
    e1: E1Config
    e2: E2Config
    e4: E4Config
    e5: E5Config


@dataclass(frozen=True)
class BootstrapConfig:
    n_resamples: int
    alpha: float
    equivalence_threshold: float


@dataclass(frozen=True)
class CacheConfig:
    dir: str
    enabled: bool


@dataclass(frozen=True)
class AppConfig:
    seed: int
    corpus: CorpusConfig
    chunk: ChunkConfig
    queries: QueriesConfig
    strategies: StrategiesConfig
    models: ModelsConfig
    retry: RetryConfig
    experiments: ExperimentsConfig
    bootstrap: BootstrapConfig
    cache: CacheConfig


def _mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:3]}...{secret[-4:]}"


def _parse_dotenv(dotenv_path: Path) -> dict[str, str]:
    if not dotenv_path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        cleaned = val.strip().strip('"').strip("'")
        values[key.strip()] = cleaned
    return values


def _pick_env(name: str, dotenv_vals: dict[str, str], default: str | None = None) -> str | None:
    env_val = os.environ.get(name)
    if env_val is not None and env_val.strip():
        return env_val.strip()
    file_val = dotenv_vals.get(name)
    if file_val is not None and file_val.strip():
        return file_val.strip()
    return default


def load_env_settings(
    dotenv_path: Path | None = None,
    *,
    cache_dir_override: Path | None = None,
) -> EnvSettings:
    """Load credentials and runtime overrides without touching module-level state."""
    target_env = dotenv_path if dotenv_path is not None else Path(".env")
    dotenv_vals = _parse_dotenv(target_env)
    raw_cache = _pick_env("RB_CACHE_DIR", dotenv_vals, DEFAULT_CACHE_DIR) or DEFAULT_CACHE_DIR
    resolved_cache = cache_dir_override or Path(raw_cache).expanduser()
    return EnvSettings(
        siliconflow_api_key=_pick_env("SILICONFLOW_API_KEY", dotenv_vals),
        siliconflow_base_url=(
            _pick_env("SILICONFLOW_BASE_URL", dotenv_vals, DEFAULT_SILICONFLOW_BASE_URL)
            or DEFAULT_SILICONFLOW_BASE_URL
        ).rstrip("/"),
        deepseek_api_key=_pick_env("DEEPSEEK_API_KEY", dotenv_vals),
        deepseek_base_url=(
            _pick_env("DEEPSEEK_BASE_URL", dotenv_vals, DEFAULT_DEEPSEEK_BASE_URL)
            or DEFAULT_DEEPSEEK_BASE_URL
        ).rstrip("/"),
        embed_model=_pick_env("EMBED_MODEL", dotenv_vals),
        rerank_model=_pick_env("RERANK_MODEL", dotenv_vals),
        generate_model=_pick_env("GENERATE_MODEL", dotenv_vals),
        cache_dir=resolved_cache,
    )


def _expect_dict(
    raw: Any,
    path: str,
    required_keys: set[str],
    optional_keys: set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"Expected object at '{path}'", details={"field": path})
    allowed = required_keys | (optional_keys or set())
    missing = sorted(required_keys - set(raw.keys()))
    if missing:
        full_path = f"{path}.{missing[0]}" if path else missing[0]
        raise ConfigError(
            f"Missing required config field: '{full_path}'",
            code="ERR_CONFIG_MISSING",
            details={"field": full_path},
        )
    unknown = sorted(set(raw.keys()) - allowed)
    if unknown:
        full_path = f"{path}.{unknown[0]}" if path else unknown[0]
        raise ConfigError(
            f"Unknown config field: '{full_path}'",
            code="ERR_CONFIG_UNKNOWN",
            details={"field": full_path},
        )
    return raw


def _expect_int(val: Any, path: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ConfigError(
            f"Expected int at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return val


def _expect_float(val: Any, path: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ConfigError(
            f"Expected number at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return float(val)


def _expect_str(val: Any, path: str) -> str:
    if not isinstance(val, str) or not val:
        raise ConfigError(
            f"Expected non-empty str at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return val


def _expect_bool(val: Any, path: str) -> bool:
    if not isinstance(val, bool):
        raise ConfigError(
            f"Expected bool at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return val


def _expect_int_tuple(val: Any, path: str) -> tuple[int, ...]:
    if not isinstance(val, list) or not val:
        raise ConfigError(
            f"Expected non-empty int list at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return tuple(_expect_int(item, f"{path}[{idx}]") for idx, item in enumerate(val))


def _expect_float_tuple(val: Any, path: str) -> tuple[float, ...]:
    if not isinstance(val, list) or not val:
        raise ConfigError(
            f"Expected non-empty number list at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return tuple(_expect_float(item, f"{path}[{idx}]") for idx, item in enumerate(val))


def _expect_str_tuple(val: Any, path: str) -> tuple[str, ...]:
    if not isinstance(val, list) or not val:
        raise ConfigError(
            f"Expected non-empty str list at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    return tuple(_expect_str(item, f"{path}[{idx}]") for idx, item in enumerate(val))


def _parse_experiments(raw_exp: Any) -> ExperimentsConfig:
    exp = _expect_dict(raw_exp, "experiments", {"e1", "e2", "e4", "e5"})
    e1 = _expect_dict(exp["e1"], "experiments.e1", {"queries", "budgets"})
    e2 = _expect_dict(exp["e2"], "experiments.e2", {"queries", "budget", "pools"})
    e4 = _expect_dict(exp["e4"], "experiments.e4", {"slice_by"})
    e5 = _expect_dict(exp["e5"], "experiments.e5", {"queries", "budget"})
    return ExperimentsConfig(
        e1=E1Config(
            queries=_expect_str(e1["queries"], "experiments.e1.queries"),
            budgets=_expect_int_tuple(e1["budgets"], "experiments.e1.budgets"),
        ),
        e2=E2Config(
            queries=_expect_str(e2["queries"], "experiments.e2.queries"),
            budget=_expect_int(e2["budget"], "experiments.e2.budget"),
            pools=_expect_int_tuple(e2["pools"], "experiments.e2.pools"),
        ),
        e4=E4Config(slice_by=_expect_str_tuple(e4["slice_by"], "experiments.e4.slice_by")),
        e5=E5Config(
            queries=_expect_str(e5["queries"], "experiments.e5.queries"),
            budget=_expect_int(e5["budget"], "experiments.e5.budget"),
        ),
    )


def _resolve_model(
    models_dict: dict[str, Any], key: str, env_val: str | None, env_name: str
) -> str:
    path = f"models.{key}"
    raw_val = models_dict.get(key)
    if raw_val is not None and (not isinstance(raw_val, str) or not raw_val.strip()):
        raise ConfigError(
            f"Expected non-empty str or null at '{path}'",
            code="ERR_CONFIG_TYPE",
            details={"field": path},
        )
    if env_val and env_val.strip():
        return env_val.strip()
    if isinstance(raw_val, str) and raw_val.strip():
        return raw_val.strip()
    raise ConfigError(
        f"Missing required config field: '{path}' (or set {env_name} in env)",
        code="ERR_CONFIG_MISSING",
        details={"field": path, "env": env_name},
    )


def _parse_core_sections(
    root: dict[str, Any], env: EnvSettings | None
) -> tuple[
    CorpusConfig,
    ChunkConfig,
    QueriesConfig,
    StrategiesConfig,
    ModelsConfig,
]:
    corpus = _expect_dict(root["corpus"], "corpus", {"path", "max_docs", "max_chars"})
    chunk = _expect_dict(root["chunk"], "chunk", {"budgets", "overlap_ratio", "min_tokens"})
    queries = _expect_dict(root["queries"], "queries", {"manual", "synthetic"})
    strategies = _expect_dict(
        root["strategies"], "strategies", {"enabled", "k", "recall_k", "rrf_k", "rerank_pool"}
    )
    models = _expect_dict(
        root["models"],
        "models",
        {"batch_size", "timeout_s"},
        optional_keys={"embed", "rerank", "generate"},
    )
    return (
        CorpusConfig(
            path=_expect_str(corpus["path"], "corpus.path"),
            max_docs=_expect_int(corpus["max_docs"], "corpus.max_docs"),
            max_chars=_expect_int(corpus["max_chars"], "corpus.max_chars"),
        ),
        ChunkConfig(
            budgets=_expect_int_tuple(chunk["budgets"], "chunk.budgets"),
            overlap_ratio=_expect_float(chunk["overlap_ratio"], "chunk.overlap_ratio"),
            min_tokens=_expect_int(chunk["min_tokens"], "chunk.min_tokens"),
        ),
        QueriesConfig(
            manual=_expect_str(queries["manual"], "queries.manual"),
            synthetic=_expect_str(queries["synthetic"], "queries.synthetic"),
        ),
        StrategiesConfig(
            enabled=_expect_str_tuple(strategies["enabled"], "strategies.enabled"),
            k=_expect_int_tuple(strategies["k"], "strategies.k"),
            recall_k=_expect_int(strategies["recall_k"], "strategies.recall_k"),
            rrf_k=_expect_int(strategies["rrf_k"], "strategies.rrf_k"),
            rerank_pool=_expect_int(strategies["rerank_pool"], "strategies.rerank_pool"),
        ),
        ModelsConfig(
            embed=_resolve_model(
                models, "embed", env.embed_model if env else None, "EMBED_MODEL"
            ),
            rerank=_resolve_model(
                models, "rerank", env.rerank_model if env else None, "RERANK_MODEL"
            ),
            generate=_resolve_model(
                models, "generate", env.generate_model if env else None, "GENERATE_MODEL"
            ),
            batch_size=_expect_int(models["batch_size"], "models.batch_size"),
            timeout_s=_expect_float(models["timeout_s"], "models.timeout_s"),
        ),
    )


def load_config(path: Path, env: EnvSettings | None = None) -> AppConfig:
    """Load and strictly validate experiment configuration JSON with optional env overrides."""
    if not path.is_file():
        raise ConfigError(
            f"Config file not found: {path}",
            code="ERR_CONFIG_NOT_FOUND",
            details={"path": str(path)},
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"Invalid JSON in config file {path}: {exc}",
            code="ERR_CONFIG_JSON",
            details={"path": str(path)},
        ) from exc
    top_keys = {
        "seed", "corpus", "chunk", "queries", "strategies",
        "models", "retry", "experiments", "bootstrap", "cache",
    }
    root = _expect_dict(raw, "", top_keys)
    corpus_cfg, chunk_cfg, queries_cfg, strat_cfg, models_cfg = _parse_core_sections(root, env)
    retry = _expect_dict(root["retry"], "retry", {"max_attempts", "backoff_s", "retry_on"})
    boot = _expect_dict(
        root["bootstrap"], "bootstrap", {"n_resamples", "alpha", "equivalence_threshold"}
    )
    cache = _expect_dict(root["cache"], "cache", {"dir", "enabled"})
    return AppConfig(
        seed=_expect_int(root["seed"], "seed"),
        corpus=corpus_cfg,
        chunk=chunk_cfg,
        queries=queries_cfg,
        strategies=strat_cfg,
        models=models_cfg,
        retry=RetryConfig(
            max_attempts=_expect_int(retry["max_attempts"], "retry.max_attempts"),
            backoff_s=_expect_float_tuple(retry["backoff_s"], "retry.backoff_s"),
            retry_on=_expect_int_tuple(retry["retry_on"], "retry.retry_on"),
        ),
        experiments=_parse_experiments(root["experiments"]),
        bootstrap=BootstrapConfig(
            n_resamples=_expect_int(boot["n_resamples"], "bootstrap.n_resamples"),
            alpha=_expect_float(boot["alpha"], "bootstrap.alpha"),
            equivalence_threshold=_expect_float(
                boot["equivalence_threshold"], "bootstrap.equivalence_threshold"
            ),
        ),
        cache=CacheConfig(
            dir=_expect_str(cache["dir"], "cache.dir"),
            enabled=_expect_bool(cache["enabled"], "cache.enabled"),
        ),
    )

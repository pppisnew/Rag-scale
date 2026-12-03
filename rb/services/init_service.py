"""Idempotent non-destructive workspace initialization service."""

import json
from pathlib import Path
from typing import Any

_REQUIRED_DIRS = (
    "configs",
    "data",
    "data/raw",
    "data/annotations",
    "out",
    "out/runs",
    "out/figures",
    "docs",
    "docs/releases",
)

_ENV_EXAMPLE_TEMPLATE = """# SiliconFlow API (Embedding & Rerank)
SILICONFLOW_API_KEY=
SILICONFLOW_BASE_URL=https://api.siliconflow.cn/v1
EMBED_MODEL=BAAI/bge-m3
RERANK_MODEL=BAAI/bge-reranker-v2-m3

# DeepSeek API (Synthetic queries)
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
GENERATE_MODEL=deepseek-chat

# Local SQLite cache directory
RB_CACHE_DIR=~/.cache/retrieval-bench
"""


def _default_config_dict() -> dict[str, Any]:
    return {
        "seed": 42,
        "corpus": {"path": "data/corpus.json", "max_docs": 60, "max_chars": 400000},
        "chunk": {"budgets": [256, 512, 1024], "overlap_ratio": 0.125, "min_tokens": 20},
        "queries": {
            "manual": "data/queries_manual.jsonl",
            "synthetic": "data/queries_synthetic.jsonl",
        },
        "strategies": {
            "enabled": ["S0", "S1", "S2", "S3"],
            "k": [5, 10],
            "recall_k": 100,
            "rrf_k": 60,
            "rerank_pool": 20,
        },
        "models": {
            "embed": "BAAI/bge-m3",
            "rerank": "BAAI/bge-reranker-v2-m3",
            "generate": "deepseek-chat",
            "batch_size": 32,
            "timeout_s": 30,
        },
        "retry": {"max_attempts": 3, "backoff_s": [1, 2, 4], "retry_on": [429, 503, 504]},
        "experiments": {
            "e1": {"queries": "manual", "budgets": [256, 512, 1024]},
            "e2": {"queries": "manual", "budget": 512, "pools": [10, 20, 50, 100]},
            "e4": {"slice_by": ["category", "lang", "style"]},
            "e5": {"queries": "synthetic", "budget": 512},
        },
        "bootstrap": {"n_resamples": 2000, "alpha": 0.05, "equivalence_threshold": 0.03},
        "cache": {"dir": "~/.cache/retrieval-bench", "enabled": True},
    }


def _default_pricing_dict() -> dict[str, Any]:
    return {
        "currency": "CNY",
        "unit": "per_1m_tokens",
        "fetched_date": "2026-12-02",
        "models": {
            "BAAI/bge-m3": {
                "provider": "SiliconFlow",
                "input_price": 0.0,
                "source_url": "https://siliconflow.cn/pricing",
                "note": "Fill actual CNY per 1M tokens public price at M0 for theory_cost_per_1k",
            },
            "BAAI/bge-reranker-v2-m3": {
                "provider": "SiliconFlow",
                "input_price": 0.0,
                "source_url": "https://siliconflow.cn/pricing",
                "note": "Fill actual CNY per 1M tokens public price at M0 for theory_cost_per_1k",
            },
            "deepseek-chat": {
                "provider": "DeepSeek",
                "input_price": 2.0,
                "output_price": 8.0,
                "source_url": "https://api-docs.deepseek.com/quick_start/pricing",
                "note": "Used for synthetic query generation cost accounting",
            },
        },
    }


def _ensure_file(path: Path, content: str) -> str:
    if path.exists():
        return "skipped"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return "created"


def run_init(root: Path) -> dict[str, Any]:
    """Idempotently initialize required directories and template files without overwriting."""
    base = root.resolve()
    dirs_status: dict[str, str] = {}
    for rel in _REQUIRED_DIRS:
        target = base / rel
        if target.exists():
            dirs_status[rel] = "skipped"
        else:
            target.mkdir(parents=True, exist_ok=True)
            dirs_status[rel] = "created"

    files_status = {
        ".env.example": _ensure_file(base / ".env.example", _ENV_EXAMPLE_TEMPLATE),
        "configs/default.json": _ensure_file(
            base / "configs/default.json",
            json.dumps(_default_config_dict(), indent=2, ensure_ascii=False) + "\n",
        ),
        "configs/pricing.json": _ensure_file(
            base / "configs/pricing.json",
            json.dumps(_default_pricing_dict(), indent=2, ensure_ascii=False) + "\n",
        ),
    }
    return {"root": str(base), "directories": dirs_status, "files": files_status}

"""Unit tests for HTTP connection reset retries, sub-batch caching, and safe degradation."""

import json
from pathlib import Path
from typing import Any

import pytest

from rb.clients import http as http_mod
from rb.clients import siliconflow as sf_mod
from rb.clients.cache import CacheStore
from rb.config import ModelsConfig, RetryConfig
from rb.errors import (
    APITimeoutError,
    APIUnavailableError,
    ConnectionResetAPIError,
    RateLimitError,
)


def _retry_cfg() -> RetryConfig:
    return RetryConfig(max_attempts=3, backoff_s=(0.0, 0.0, 0.0), retry_on=(429, 503, 504))


def _models_cfg() -> ModelsConfig:
    return ModelsConfig(
        embed="BAAI/bge-m3",
        rerank="BAAI/bge-reranker-v2-m3",
        generate="deepseek-chat",
        batch_size=32,
        timeout_s=5.0,
    )


def test_post_json_retries_connection_reset_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    monkeypatch.setattr(http_mod.time, "sleep", lambda _: None)

    def fake_post(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout_s: float
    ) -> tuple[int, str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionResetAPIError("peer reset")
        return 200, json.dumps({"ok": True})

    monkeypatch.setattr(http_mod, "_post_once", fake_post)
    res = http_mod.post_json("https://api.example.com", {}, {}, 5.0, _retry_cfg())
    assert res == {"ok": True}
    assert calls == 2


def test_post_json_exhausts_timeout_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    monkeypatch.setattr(http_mod.time, "sleep", lambda _: None)

    def fake_post(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout_s: float
    ) -> tuple[int, str]:
        nonlocal calls
        calls += 1
        raise APITimeoutError("timed out")

    monkeypatch.setattr(http_mod, "_post_once", fake_post)
    with pytest.raises(APITimeoutError) as exc_info:
        http_mod.post_json("https://api.example.com", {}, {}, 5.0, _retry_cfg())
    assert calls == 3
    assert exc_info.value.details["attempts"] == 3


def test_post_json_does_not_retry_http_401(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    monkeypatch.setattr(http_mod.time, "sleep", lambda _: None)

    def fake_post(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout_s: float
    ) -> tuple[int, str]:
        nonlocal calls
        calls += 1
        return 401, '{"error":"invalid api key"}'

    monkeypatch.setattr(http_mod, "_post_once", fake_post)
    with pytest.raises(APIUnavailableError) as exc_info:
        http_mod.post_json("https://api.example.com", {}, {}, 5.0, _retry_cfg())
    assert calls == 1
    assert exc_info.value.retryable is False
    assert exc_info.value.details["status"] == 401


def test_post_json_retries_429_and_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_mod.time, "sleep", lambda _: None)
    seq = iter([(503, "busy"), (429, "limit"), (200, '{"done":1}')])
    monkeypatch.setattr(http_mod, "_post_once", lambda *_: next(seq))
    assert http_mod.post_json("https://api.example.com", {}, {}, 5.0, _retry_cfg()) == {"done": 1}

    monkeypatch.setattr(http_mod, "_post_once", lambda *_: (429, "still limited"))
    with pytest.raises(RateLimitError) as rl_exc:
        http_mod.post_json("https://api.example.com", {}, {}, 5.0, _retry_cfg())
    assert rl_exc.value.details["attempts"] == 3


def test_rerank_sub_batch_partial_cache_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = CacheStore(tmp_path)
    client = sf_mod.SiliconFlowClient(
        "sk-real-key", "https://api.siliconflow.cn/v1", _models_cfg(), _retry_cfg(), cache
    )
    docs = [(f"doc#{i:04d}", f"document text {i}") for i in range(25)]
    batch_sizes: list[int] = []
    fail_second = True

    def fake_post_json(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        timeout_s: float,
        retry_cfg: RetryConfig,
    ) -> dict[str, Any]:
        nonlocal fail_second
        n = len(payload["documents"])
        batch_sizes.append(n)
        if fail_second and len(batch_sizes) == 2:
            fail_second = False
            raise ConnectionResetAPIError("reset on second batch", details={"attempts": 3})
        return {
            "results": [
                {"index": idx, "relevance_score": 0.9 - idx * 0.01} for idx in range(n)
            ],
            "meta": {"tokens": {"input_tokens": 10}},
        }

    monkeypatch.setattr(sf_mod, "post_json", fake_post_json)
    with pytest.raises(ConnectionResetAPIError) as exc_info:
        client.rerank("test query", docs)
    assert exc_info.value.details["completed_pairs"] == 20
    assert exc_info.value.details["resumable"] is True
    assert batch_sizes == [20, 5]

    batch_sizes.clear()
    resumed = client.rerank("test query", docs)
    assert resumed.available is True
    assert resumed.cache_hits == 20
    assert len(resumed.scores) == 25
    assert batch_sizes == [5]


def test_rerank_degrade_on_error_returns_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = CacheStore(tmp_path)
    client = sf_mod.SiliconFlowClient(
        "sk-real-key", "https://api.siliconflow.cn/v1", _models_cfg(), _retry_cfg(), cache
    )

    def fail_post(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise ConnectionResetAPIError("connection reset by peer")

    monkeypatch.setattr(sf_mod, "post_json", fail_post)
    res = client.rerank("q", [("doc#0001", "hello")], degrade_on_error=True)
    assert res.available is False
    assert res.scores == []
    assert res.degraded_reason is not None
    assert "ERR_API_CONNECTION_RESET" in res.degraded_reason


def test_embed_with_key_never_falls_back_to_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = CacheStore(tmp_path)
    client = sf_mod.SiliconFlowClient(
        "sk-real-key", "https://api.siliconflow.cn/v1", _models_cfg(), _retry_cfg(), cache
    )

    def fail_post(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise ConnectionResetAPIError("connection reset by peer")

    monkeypatch.setattr(sf_mod, "post_json", fail_post)
    with pytest.raises(ConnectionResetAPIError) as exc_info:
        client.embed(["never fallback to placeholder"])
    assert exc_info.value.details["completed_items"] == 0
    assert exc_info.value.details["resumable"] is True

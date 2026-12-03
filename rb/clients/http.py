"""HTTP GET/POST helpers using httpx with stdlib urllib fallback and transport retries."""

import http.client
import json
import ssl
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from rb.config import RetryConfig
from rb.errors import (
    APITimeoutError,
    APIUnavailableError,
    ConnectionResetAPIError,
    ExternalAPIError,
    RateLimitError,
)

try:
    import httpx as _httpx
except ImportError:  # pragma: no cover - optional dependency fallback
    _httpx = None


def has_httpx() -> bool:
    """Return True when httpx is installed."""
    return _httpx is not None


def _request_once_httpx(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    headers: dict[str, str],
    timeout_s: float,
) -> tuple[int, str]:
    assert _httpx is not None
    merged_headers = {"Connection": "close", **headers}
    transport_errors = (
        _httpx.RemoteProtocolError,
        _httpx.ConnectError,
        _httpx.ReadError,
        _httpx.WriteError,
        ConnectionResetError,
        BrokenPipeError,
        ssl.SSLEOFError,
    )
    try:
        with _httpx.Client(timeout=timeout_s, http2=False, follow_redirects=True) as client:
            resp = client.request(method, url, json=payload, headers=merged_headers)
        return resp.status_code, resp.text
    except _httpx.TimeoutException as exc:
        raise APITimeoutError(f"Request timed out after {timeout_s}s: {url}") from exc
    except transport_errors as exc:
        raise ConnectionResetAPIError(f"Connection reset/transport error for {url}: {exc}") from exc
    except _httpx.HTTPError as exc:
        raise APIUnavailableError(f"HTTP transport error for {url}: {exc}") from exc


def _request_once_urllib(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    headers: dict[str, str],
    timeout_s: float,
) -> tuple[int, str]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    merged_headers = {"Connection": "close", **headers}
    if payload is not None:
        merged_headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=body, headers=merged_headers, method=method)
    reset_errors = (
        http.client.RemoteDisconnected,
        ConnectionResetError,
        BrokenPipeError,
        ssl.SSLEOFError,
    )
    try:
        with urlopen(req, timeout=timeout_s) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="replace")
    except TimeoutError as exc:
        raise APITimeoutError(f"Request timed out after {timeout_s}s: {url}") from exc
    except reset_errors as exc:
        raise ConnectionResetAPIError(f"Connection reset for {url}: {exc}") from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise APITimeoutError(f"Request timed out after {timeout_s}s: {url}") from exc
        raise ConnectionResetAPIError(f"URL transport error for {url}: {exc.reason}") from exc


def _post_once(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout_s: float
) -> tuple[int, str]:
    if _httpx is not None:
        return _request_once_httpx("POST", url, payload, headers, timeout_s)
    return _request_once_urllib("POST", url, payload, headers, timeout_s)


def _get_once(url: str, headers: dict[str, str], timeout_s: float) -> tuple[int, str]:
    if _httpx is not None:
        return _request_once_httpx("GET", url, None, headers, timeout_s)
    return _request_once_urllib("GET", url, None, headers, timeout_s)


def _backoff_seconds(retry_cfg: RetryConfig, attempt_index: int) -> float:
    if attempt_index < len(retry_cfg.backoff_s):
        return retry_cfg.backoff_s[attempt_index]
    return retry_cfg.backoff_s[-1]


def _parse_json_object(body: str, url: str) -> dict[str, Any]:
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise APIUnavailableError(f"Invalid JSON response from {url}") from exc
    if not isinstance(parsed, dict):
        raise APIUnavailableError(f"Expected JSON object from {url}")
    return parsed


def _raise_http_status_error(
    status: int, body: str, url: str, attempts: int, *, retryable: bool
) -> None:
    details = {"status": status, "url": url, "attempts": attempts}
    if status == 429:
        raise RateLimitError(f"Rate limited (429) at {url}: {body[:200]}", details=details)
    raise APIUnavailableError(
        f"HTTP {status} from {url}: {body[:200]}",
        details=details,
        retryable=retryable,
    )


def _execute_with_retry(
    caller: Any,
    url: str,
    retry_cfg: RetryConfig,
) -> str:
    for attempt in range(retry_cfg.max_attempts):
        try:
            status, body = caller()
        except ExternalAPIError as exc:
            if exc.retryable and attempt + 1 < retry_cfg.max_attempts:
                time.sleep(_backoff_seconds(retry_cfg, attempt))
                continue
            exc.details["attempts"] = attempt + 1
            raise
        if 200 <= status < 300:
            return body
        is_transient = status in retry_cfg.retry_on
        if is_transient and attempt + 1 < retry_cfg.max_attempts:
            time.sleep(_backoff_seconds(retry_cfg, attempt))
            continue
        _raise_http_status_error(status, body, url, attempt + 1, retryable=is_transient)
    raise APIUnavailableError(f"Exhausted retries for {url}", details={"url": url})


def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout_s: float,
    retry_cfg: RetryConfig,
) -> dict[str, Any]:
    """POST JSON payload with bounded retries on transient status codes and connection resets."""
    body = _execute_with_retry(
        lambda: _post_once(url, payload, headers, timeout_s), url, retry_cfg
    )
    return _parse_json_object(body, url)


def get_text(
    url: str,
    timeout_s: float,
    retry_cfg: RetryConfig,
    headers: dict[str, str] | None = None,
) -> str:
    """GET UTF-8 text response with bounded retries on transient errors."""
    req_headers = headers or {}
    return _execute_with_retry(lambda: _get_once(url, req_headers, timeout_s), url, retry_cfg)

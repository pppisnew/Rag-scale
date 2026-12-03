"""DeepSeek API client for synthetic query generation and M0 connectivity probes."""

from dataclasses import dataclass

from rb.clients.http import post_json
from rb.config import RetryConfig
from rb.errors import APIUnavailableError


@dataclass(frozen=True)
class ChatResult:
    """Structured response from DeepSeek chat completions."""

    content: str
    prompt_tokens: int
    completion_tokens: int


class DeepSeekClient:
    """Minimal deterministic client for DeepSeek chat completions."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str,
        model: str,
        timeout_s: float,
        retry: RetryConfig,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.retry = retry

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.0,
        max_tokens: int = 256,
    ) -> ChatResult:
        """Send a deterministic chat completion request to DeepSeek."""
        if not self.api_key:
            raise APIUnavailableError("DEEPSEEK_API_KEY is missing", code="ERR_API_KEY_MISSING")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        resp = post_json(
            f"{self.base_url}/chat/completions", payload, headers, self.timeout_s, self.retry
        )
        choices = resp.get("choices", [])
        if not choices:
            raise APIUnavailableError("Empty choices returned by DeepSeek")
        content = str(choices[0]["message"]["content"]).strip()
        usage = resp.get("usage", {})
        return ChatResult(
            content=content,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
        )

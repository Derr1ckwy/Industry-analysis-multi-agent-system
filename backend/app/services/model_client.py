from dataclasses import dataclass
from time import perf_counter, sleep
from typing import Any, Protocol

import requests

from app.core.config import Settings


class ModelProviderError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class ModelRequest:
    system_prompt: str
    user_prompt: str
    json_mode: bool = False
    max_tokens: int | None = None


@dataclass(frozen=True)
class ModelResult:
    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    estimated_cost: str = "0"

    def usage_payload(self, *, node: str) -> dict[str, Any]:
        return {
            "node": node,
            "provider": self.provider,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_ms": self.latency_ms,
            "estimated_cost": self.estimated_cost,
        }


class ChatModelClient(Protocol):
    def generate(self, request: ModelRequest) -> ModelResult: ...


class OpenAICompatibleChatClient:
    def __init__(
        self,
        settings: Settings,
        http_session: requests.Session | None = None,
    ) -> None:
        if settings.model_provider != "openai_compatible":
            raise ValueError("OpenAICompatibleChatClient requires openai_compatible provider")
        self.settings = settings
        self.http_session = http_session or requests.Session()

    def generate(self, request: ModelRequest) -> ModelResult:
        started_at = perf_counter()
        if self.settings.model_api_key is None:
            raise ModelProviderError("Model API key is not configured")
        for attempt in range(self.settings.model_max_attempts):
            try:
                result = self._generate_once(request)
                return ModelResult(
                    content=result[0],
                    provider=self.settings.model_provider,
                    model=self.settings.model_name,
                    prompt_tokens=result[1],
                    completion_tokens=result[2],
                    latency_ms=max(0, round((perf_counter() - started_at) * 1000)),
                )
            except ModelProviderError as exc:
                retrying = attempt + 1 < self.settings.model_max_attempts
                if not exc.retryable or not retrying:
                    raise
                if self.settings.model_retry_backoff_seconds:
                    sleep(self.settings.model_retry_backoff_seconds * (2**attempt))
        raise AssertionError("Model retry loop must return or raise")

    def _generate_once(self, request: ModelRequest) -> tuple[str, int, int]:
        api_key = self.settings.model_api_key
        payload = {
            "model": self.settings.model_name,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": self.settings.model_temperature,
            "max_tokens": request.max_tokens or self.settings.model_max_tokens,
        }
        if request.json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            response = self.http_session.post(
                f"{self.settings.model_base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key.get_secret_value()}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self.settings.model_request_timeout_seconds,
            )
            response.raise_for_status()
            response_payload = response.json()
        except requests.RequestException as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            retryable = (
                status_code is None or status_code in {408, 409, 425, 429} or status_code >= 500
            )
            raise ModelProviderError("Model provider request failed", retryable=retryable) from exc
        except ValueError as exc:
            raise ModelProviderError("Model provider returned invalid JSON") from exc

        try:
            content = str(response_payload["choices"][0]["message"]["content"]).strip()
            usage = response_payload.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens", 0))
            completion_tokens = int(usage.get("completion_tokens", 0))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModelProviderError("Model provider returned an invalid response") from exc
        if not content:
            raise ModelProviderError("Model provider returned empty content")
        return content, prompt_tokens, completion_tokens


def create_model_client(settings: Settings) -> ChatModelClient | None:
    if settings.model_provider == "offline":
        return None
    return OpenAICompatibleChatClient(settings)

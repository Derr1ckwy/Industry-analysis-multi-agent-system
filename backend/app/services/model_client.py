from dataclasses import dataclass
from time import perf_counter
from typing import Any, Protocol

import requests

from app.core.config import Settings


class ModelProviderError(RuntimeError):
    """Raised when a configured model provider cannot return a valid response."""


@dataclass(frozen=True)
class ModelRequest:
    system_prompt: str
    user_prompt: str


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
        api_key = self.settings.model_api_key
        if api_key is None:
            raise ModelProviderError("Model API key is not configured")

        try:
            response = self.http_session.post(
                f"{self.settings.model_base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key.get_secret_value()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.settings.model_name,
                    "messages": [
                        {"role": "system", "content": request.system_prompt},
                        {"role": "user", "content": request.user_prompt},
                    ],
                    "temperature": self.settings.model_temperature,
                    "max_tokens": self.settings.model_max_tokens,
                },
                timeout=self.settings.model_request_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise ModelProviderError("Model provider request failed") from exc

        try:
            content = str(payload["choices"][0]["message"]["content"]).strip()
            usage = payload.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens", 0))
            completion_tokens = int(usage.get("completion_tokens", 0))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModelProviderError("Model provider returned an invalid response") from exc
        if not content:
            raise ModelProviderError("Model provider returned empty content")

        latency_ms = max(0, round((perf_counter() - started_at) * 1000))
        return ModelResult(
            content=content,
            provider=self.settings.model_provider,
            model=self.settings.model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
        )


def create_model_client(settings: Settings) -> ChatModelClient | None:
    if settings.model_provider == "offline":
        return None
    return OpenAICompatibleChatClient(settings)

from typing import Protocol

import requests

from app.core.config import Settings


class EmbeddingProviderError(RuntimeError):
    pass


class EmbeddingClient(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAICompatibleEmbeddingClient:
    def __init__(self, settings: Settings, http_session: requests.Session | None = None) -> None:
        self.settings = settings
        self.http_session = http_session or requests.Session()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        api_key = self.settings.embedding_api_key
        if api_key is None:
            raise EmbeddingProviderError("Embedding API key is not configured")
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.settings.embedding_batch_size):
            batch = texts[start : start + self.settings.embedding_batch_size]
            vectors.extend(self._embed_batch(batch, api_key.get_secret_value()))
        return vectors

    def _embed_batch(self, texts: list[str], api_key: str) -> list[list[float]]:
        try:
            response = self.http_session.post(
                f"{self.settings.embedding_base_url.rstrip('/')}/embeddings",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={"model": self.settings.embedding_model, "input": texts},
                timeout=self.settings.embedding_request_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
            items = sorted(payload["data"], key=lambda item: item["index"])
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise EmbeddingProviderError("Embedding provider request failed") from exc
        if len(items) != len(texts):
            raise EmbeddingProviderError("Embedding provider returned an invalid item count")
        vectors: list[list[float]] = []
        try:
            for item in items:
                vector = [float(value) for value in item["embedding"]]
                if not vector:
                    raise ValueError("Empty embedding")
                vectors.append(vector)
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingProviderError("Embedding provider returned an invalid vector") from exc
        if len({len(vector) for vector in vectors}) != 1:
            raise EmbeddingProviderError("Embedding provider returned inconsistent dimensions")
        return vectors


def create_embedding_client(settings: Settings) -> EmbeddingClient:
    return OpenAICompatibleEmbeddingClient(settings)

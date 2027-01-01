from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.embedding_client import (
    EmbeddingProviderError,
    OpenAICompatibleEmbeddingClient,
)


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


class FakeSession:
    def __init__(self, payloads: list[dict]) -> None:
        self.payloads = payloads
        self.requests: list[dict] = []

    def post(self, url: str, **kwargs) -> FakeResponse:
        self.requests.append({"url": url, **kwargs})
        return FakeResponse(self.payloads[len(self.requests) - 1])


def settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "_env_file": None,
        "database_url": f"sqlite:///{(tmp_path / 'embedding.db').as_posix()}",
        "storage_dir": tmp_path,
        "workflow_checkpoint_path": tmp_path / "checkpoint.sqlite",
        "retrieval_backend": "chroma",
        "embedding_api_key": "test-secret",
        "embedding_model": "embedding-test",
        "embedding_batch_size": 2,
    }
    values.update(overrides)
    return Settings(**values)


def test_embedding_client_batches_and_preserves_response_order(tmp_path: Path) -> None:
    session = FakeSession(
        [
            {
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3]},
                    {"index": 0, "embedding": [0.1, 0.4]},
                ]
            },
            {"data": [{"index": 0, "embedding": [0.5, 0.6]}]},
        ]
    )
    client = OpenAICompatibleEmbeddingClient(settings(tmp_path), session)

    vectors = client.embed(["first", "second", "third"])

    assert vectors == [[0.1, 0.4], [0.2, 0.3], [0.5, 0.6]]
    assert len(session.requests) == 2
    assert session.requests[0]["json"]["input"] == ["first", "second"]
    assert session.requests[0]["headers"]["Authorization"] == "Bearer test-secret"
    assert session.requests[0]["url"].endswith("/embeddings")


def test_embedding_client_rejects_inconsistent_dimensions(tmp_path: Path) -> None:
    session = FakeSession(
        [{"data": [{"index": 0, "embedding": [0.1]}, {"index": 1, "embedding": [0.2, 0.3]}]}]
    )
    client = OpenAICompatibleEmbeddingClient(settings(tmp_path), session)

    with pytest.raises(EmbeddingProviderError):
        client.embed(["first", "second"])


def test_chroma_configuration_requires_embedding_credentials(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as error:
        settings(tmp_path, embedding_api_key="")

    assert "IRA_EMBEDDING_API_KEY" in str(error.value)

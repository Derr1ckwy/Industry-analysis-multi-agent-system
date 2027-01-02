from pathlib import Path

import pytest
import requests
from pydantic import ValidationError

from app.core.config import Settings
from app.services.model_client import ModelRequest, OpenAICompatibleChatClient


class FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "choices": [{"message": {"content": "# 行业报告\n\n有据可查 [1]"}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 80},
        }


class FakeSession:
    def __init__(self) -> None:
        self.request: dict | None = None

    def post(self, url: str, **kwargs) -> FakeResponse:
        self.request = {"url": url, **kwargs}
        return FakeResponse()


class FlakySession(FakeSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def post(self, url: str, **kwargs) -> FakeResponse:
        self.calls += 1
        if self.calls == 1:
            raise requests.Timeout("Injected timeout")
        return super().post(url, **kwargs)


def model_settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "_env_file": None,
        "database_url": f"sqlite:///{(tmp_path / 'model.db').as_posix()}",
        "storage_dir": tmp_path,
        "workflow_checkpoint_path": tmp_path / "workflow.sqlite",
        "model_provider": "openai_compatible",
        "model_api_key": "test-secret-key",
        "model_base_url": "https://model.example/v1",
        "model_name": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def test_openai_compatible_client_sends_request_and_parses_usage(tmp_path: Path) -> None:
    settings = model_settings(tmp_path)
    session = FakeSession()
    client = OpenAICompatibleChatClient(settings, session)

    result = client.generate(ModelRequest(system_prompt="system", user_prompt="user"))

    assert result.content.startswith("# 行业报告")
    assert result.prompt_tokens == 120
    assert result.completion_tokens == 80
    assert result.provider == "openai_compatible"
    assert result.model == "test-model"
    assert session.request is not None
    assert session.request["url"] == "https://model.example/v1/chat/completions"
    assert session.request["headers"]["Authorization"] == "Bearer test-secret-key"
    assert session.request["json"]["messages"][1]["content"] == "user"


def test_openai_compatible_client_retries_transient_timeout_and_supports_json_mode(
    tmp_path: Path,
) -> None:
    settings = model_settings(
        tmp_path,
        model_max_attempts=2,
        model_retry_backoff_seconds=0,
    )
    session = FlakySession()
    client = OpenAICompatibleChatClient(settings, session)

    result = client.generate(
        ModelRequest(system_prompt="system", user_prompt="user", json_mode=True)
    )

    assert result.content
    assert session.calls == 2
    assert session.request["json"]["response_format"] == {"type": "json_object"}


def test_online_model_configuration_requires_credentials(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as error:
        model_settings(tmp_path, model_api_key="")

    assert "IRA_MODEL_API_KEY" in str(error.value)


def test_model_request_can_override_token_limit(tmp_path: Path) -> None:
    settings = model_settings(tmp_path)
    session = FakeSession()
    client = OpenAICompatibleChatClient(settings, session)

    client.generate(ModelRequest(system_prompt="system", user_prompt="user", max_tokens=1234))

    assert session.request["json"]["max_tokens"] == 1234

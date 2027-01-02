from app.core.config import Settings
from app.services.model_client import ModelRequest, create_model_client


def main() -> None:
    settings = Settings()
    client = create_model_client(settings)
    if client is None:
        raise SystemExit(
            "Model provider is offline. Configure the OpenAI-compatible provider and API key."
        )
    result = client.generate(
        ModelRequest(
            system_prompt="You are a connectivity check. Reply briefly in Chinese.",
            user_prompt="请只回复“模型连接成功”。",
            max_tokens=64,
        )
    )
    print(f"provider={result.provider}")
    print(f"model={result.model}")
    print(f"response={result.content}")
    print(f"prompt_tokens={result.prompt_tokens}")
    print(f"completion_tokens={result.completion_tokens}")
    print(f"latency_ms={result.latency_ms}")


if __name__ == "__main__":
    main()

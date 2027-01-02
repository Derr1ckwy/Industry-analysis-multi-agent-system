from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.errors import SourceValidationError
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher


def public_dns_resolver(host: str, port: int, **_kwargs) -> list[tuple]:
    return [(2, 1, 6, "", ("93.184.216.34", port))]


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        payload: bytes = b"",
        headers: dict[str, str] | None = None,
        encoding: str | None = "utf-8",
    ) -> None:
        self.status_code = status_code
        self.payload = payload
        self.headers = headers or {}
        self.encoding = encoding
        self.closed = False

    def iter_content(self, chunk_size: int):
        del chunk_size
        yield self.payload

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[dict] = []
        self.trust_env = True

    def get(self, url: str, **kwargs) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


def settings(tmp_path: Path, *, max_web_bytes: int = 1024) -> Settings:
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'web.db').as_posix()}",
        storage_dir=tmp_path,
        workflow_checkpoint_path=tmp_path / "workflow.sqlite",
        max_web_bytes=max_web_bytes,
    )


def test_fetcher_extracts_visible_html_and_title(tmp_path: Path) -> None:
    html = (
        b"<html><head><title>Industry Report</title><style>hidden</style></head>"
        b"<body><h1>Market</h1><script>ignore()</script><p>Useful evidence.</p></body></html>"
    )
    response = FakeResponse(200, html, {"Content-Type": "text/html; charset=utf-8"})
    session = FakeSession([response])
    fetcher = SafeWebFetcher(
        settings(tmp_path),
        URLSafetyValidator(resolver=public_dns_resolver),
        session,
    )

    document = fetcher.fetch("https://example.com/report")

    assert document.final_url == "https://example.com/report"
    assert document.title == "Industry Report"
    assert "Market" in document.text
    assert "Useful evidence." in document.text
    assert "hidden" not in document.text
    assert "ignore" not in document.text
    assert session.calls[0]["allow_redirects"] is False
    assert session.trust_env is False
    assert response.closed is True


def test_fetcher_prefers_article_body_and_removes_navigation(tmp_path: Path) -> None:
    html = (
        b"<html><head><title>Monthly</title></head><body><nav>Navigation</nav>"
        b"<div class='article-body'><p>Evidence paragraph.</p>"
        b"<div><p>Nested details.</p></div></div><footer>Footer links</footer></body></html>"
    )
    session = FakeSession([FakeResponse(200, html, {"Content-Type": "text/html"})])
    fetcher = SafeWebFetcher(
        settings(tmp_path), URLSafetyValidator(resolver=public_dns_resolver), session
    )

    document = fetcher.fetch("https://example.com/report")

    assert "Evidence paragraph." in document.text
    assert "Nested details." in document.text
    assert "Navigation" not in document.text
    assert "Footer links" not in document.text


def test_fetcher_revalidates_redirect_before_second_request(tmp_path: Path) -> None:
    response = FakeResponse(302, headers={"Location": "http://127.0.0.1/private"})
    session = FakeSession([response])
    fetcher = SafeWebFetcher(
        settings(tmp_path),
        URLSafetyValidator(resolver=public_dns_resolver),
        session,
    )

    with pytest.raises(SourceValidationError) as error:
        fetcher.fetch("https://example.com/report")

    assert error.value.code == "unsafe_url"
    assert len(session.calls) == 1
    assert response.closed is True


def test_fetcher_stops_stream_when_size_limit_is_exceeded(tmp_path: Path) -> None:
    response = FakeResponse(200, b"x" * 20, {"Content-Type": "text/plain"})
    fetcher = SafeWebFetcher(
        settings(tmp_path, max_web_bytes=10),
        URLSafetyValidator(resolver=public_dns_resolver),
        FakeSession([response]),
    )

    with pytest.raises(SourceValidationError) as error:
        fetcher.fetch("https://example.com/large")

    assert error.value.code == "web_page_too_large"


def test_fetcher_rejects_invalid_content_length(tmp_path: Path) -> None:
    response = FakeResponse(
        200,
        b"content",
        {"Content-Type": "text/plain", "Content-Length": "not-a-number"},
    )
    fetcher = SafeWebFetcher(
        settings(tmp_path),
        URLSafetyValidator(resolver=public_dns_resolver),
        FakeSession([response]),
    )

    with pytest.raises(SourceValidationError) as error:
        fetcher.fetch("https://example.com/invalid-length")

    assert error.value.code == "invalid_web_response"

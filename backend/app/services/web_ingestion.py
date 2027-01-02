from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin

import requests

from app.core.config import Settings
from app.core.errors import SourceValidationError
from app.services.url_safety import URLSafetyValidator

ALLOWED_WEB_CONTENT_TYPES = {
    "text/html",
    "text/plain",
    "application/xhtml+xml",
    "text/csv",
    "application/csv",
}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class FetchedWebDocument:
    final_url: str
    title: str | None
    text: str
    content_type: str
    size_bytes: int
    redirect_count: int
    html: str | None = None


class VisibleTextParser(HTMLParser):
    BLOCK_TAGS = {
        "article",
        "blockquote",
        "br",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "main",
        "nav",
        "p",
        "section",
        "table",
        "td",
        "th",
        "tr",
    }
    IGNORED_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "form"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._ignored_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, _attrs) -> None:
        tag = tag.lower()
        if tag in self.IGNORED_TAGS:
            self._ignored_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK_TAGS and self._ignored_depth == 0:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.IGNORED_TAGS and self._ignored_depth > 0:
            self._ignored_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK_TAGS and self._ignored_depth == 0:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        value = " ".join(data.split())
        if not value:
            return
        self.parts.append(value)
        if self._in_title:
            self.title_parts.append(value)

    def result(self) -> tuple[str, str | None]:
        text = "\n".join(line.strip() for line in " ".join(self.parts).splitlines() if line.strip())
        title = " ".join(self.title_parts).strip() or None
        return text, title


class ArticleBodyParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = dict(attrs)
        if (
            self.depth == 0
            and tag == "div"
            and "article-body" in attributes.get("class", "").split()
        ):
            self.depth = 1
            return
        if self.depth > 0:
            self.depth += 1
            if tag in VisibleTextParser.BLOCK_TAGS:
                self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.depth == 0:
            return
        self.depth -= 1
        if self.depth > 0 and tag in VisibleTextParser.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.depth > 0:
            value = " ".join(data.split())
            if value:
                self.parts.append(value)

    def result(self) -> str:
        return "\n".join(line.strip() for line in " ".join(self.parts).splitlines() if line.strip())


class SafeWebFetcher:
    def __init__(
        self,
        settings: Settings,
        validator: URLSafetyValidator,
        http_session: requests.Session | None = None,
    ) -> None:
        self.settings = settings
        self.validator = validator
        self.http_session = http_session or requests.Session()
        self.http_session.trust_env = False

    def fetch(self, raw_url: str) -> FetchedWebDocument:
        current_url = raw_url
        for redirect_count in range(self.settings.max_web_redirects + 1):
            safe_url = self.validator.validate(current_url)
            response = self._request(safe_url)
            try:
                if response.status_code in REDIRECT_STATUSES:
                    if redirect_count >= self.settings.max_web_redirects:
                        raise SourceValidationError(
                            "too_many_redirects",
                            "Web page exceeded the configured redirect limit",
                            status_code=502,
                        )
                    location = response.headers.get("Location")
                    if not location:
                        raise SourceValidationError(
                            "invalid_redirect",
                            "Web page returned a redirect without a target",
                            status_code=502,
                        )
                    current_url = urljoin(safe_url, location)
                    continue

                if response.status_code != 200:
                    raise SourceValidationError(
                        "web_fetch_failed",
                        f"Web page returned HTTP {response.status_code}",
                        status_code=502,
                    )
                content_type = self._content_type(response)
                payload = self._read_limited(response)
                text, title, raw_html = self._decode(payload, response, content_type)
                if not text.strip():
                    raise SourceValidationError(
                        "empty_web_page", "Web page did not contain readable text"
                    )
                return FetchedWebDocument(
                    final_url=safe_url,
                    title=title,
                    text=text,
                    content_type=content_type,
                    size_bytes=len(payload),
                    redirect_count=redirect_count,
                    html=raw_html,
                )
            finally:
                response.close()

        raise AssertionError("redirect loop must return or raise")

    def _request(self, url: str):
        try:
            return self.http_session.get(
                url,
                allow_redirects=False,
                stream=True,
                timeout=self.settings.web_request_timeout_seconds,
                headers={"User-Agent": self.settings.web_user_agent},
            )
        except requests.RequestException as exc:
            raise SourceValidationError(
                "web_fetch_failed", "Web page request failed", status_code=502
            ) from exc

    def _content_type(self, response) -> str:
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
        if content_type not in ALLOWED_WEB_CONTENT_TYPES:
            raise SourceValidationError(
                "unsupported_web_content",
                f"Web content type '{content_type or 'unknown'}' is not supported",
                status_code=415,
            )
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise SourceValidationError(
                    "invalid_web_response",
                    "Web page returned an invalid Content-Length header",
                    status_code=502,
                ) from exc
            if declared_size > self.settings.max_web_bytes:
                raise SourceValidationError(
                    "web_page_too_large",
                    "Web page exceeds the configured size limit",
                    status_code=413,
                )
        return content_type

    def _read_limited(self, response) -> bytes:
        chunks: list[bytes] = []
        total = 0
        try:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > self.settings.max_web_bytes:
                    raise SourceValidationError(
                        "web_page_too_large",
                        "Web page exceeds the configured size limit",
                        status_code=413,
                    )
                chunks.append(chunk)
        except SourceValidationError:
            raise
        except requests.RequestException as exc:
            raise SourceValidationError(
                "web_fetch_failed", "Web page response stream failed", status_code=502
            ) from exc
        return b"".join(chunks)

    @staticmethod
    def _decode(payload: bytes, response, content_type: str) -> tuple[str, str | None, str | None]:
        encoding = response.encoding or "utf-8"
        try:
            decoded = payload.decode(encoding, errors="replace")
        except LookupError:
            decoded = payload.decode("utf-8", errors="replace")
        if content_type == "text/plain":
            return decoded.strip(), None, None
        parser = VisibleTextParser()
        parser.feed(decoded)
        text, title = parser.result()
        article_parser = ArticleBodyParser()
        article_parser.feed(decoded)
        article_text = article_parser.result()
        if article_text:
            text = article_text
        return text, title, decoded

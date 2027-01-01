import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import SplitResult, urlsplit, urlunsplit

from app.core.errors import SourceValidationError

Resolver = Callable[..., Iterable[tuple]]


class URLSafetyValidator:
    """Validates outbound URLs before any network request is attempted."""

    def __init__(self, resolver: Resolver | None = None) -> None:
        self.resolver = resolver or socket.getaddrinfo

    def validate(self, raw_url: str) -> str:
        value = raw_url.strip()
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as exc:
            raise SourceValidationError("invalid_url", "URL is malformed") from exc

        if parsed.scheme.lower() not in {"http", "https"}:
            raise SourceValidationError(
                "unsafe_url", "Only HTTP and HTTPS URLs are allowed"
            )
        if not parsed.hostname:
            raise SourceValidationError("invalid_url", "URL must include a hostname")
        if parsed.username or parsed.password:
            raise SourceValidationError("unsafe_url", "Credentials are not allowed in URLs")

        hostname = parsed.hostname.rstrip(".").lower()
        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise SourceValidationError("unsafe_url", "Localhost URLs are not allowed")

        ascii_hostname = self._to_ascii_hostname(hostname)
        self._validate_resolved_addresses(ascii_hostname, port, parsed.scheme.lower())
        return self._normalize(parsed, ascii_hostname, port)

    @staticmethod
    def _to_ascii_hostname(hostname: str) -> str:
        try:
            return hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise SourceValidationError("invalid_url", "URL hostname is invalid") from exc

    def _validate_resolved_addresses(
        self,
        hostname: str,
        port: int | None,
        scheme: str,
    ) -> None:
        literal = self._parse_ip(hostname)
        if literal is not None:
            self._ensure_global_address(literal)
            return

        service_port = port or (443 if scheme == "https" else 80)
        try:
            resolved = self.resolver(
                hostname,
                service_port,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise SourceValidationError(
                "url_resolution_failed", "URL hostname could not be resolved"
            ) from exc

        addresses = {item[4][0] for item in resolved if item and len(item) >= 5}
        if not addresses:
            raise SourceValidationError(
                "url_resolution_failed", "URL hostname did not resolve to an address"
            )
        for address in addresses:
            parsed_address = self._parse_ip(address)
            if parsed_address is None:
                raise SourceValidationError(
                    "url_resolution_failed", "URL resolved to an invalid address"
                )
            self._ensure_global_address(parsed_address)

    @staticmethod
    def _parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        try:
            return ipaddress.ip_address(value)
        except ValueError:
            return None

    @staticmethod
    def _ensure_global_address(
        address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    ) -> None:
        if not address.is_global:
            raise SourceValidationError(
                "unsafe_url", "URL resolves to a non-public network address"
            )

    @staticmethod
    def _normalize(parsed: SplitResult, hostname: str, port: int | None) -> str:
        scheme = parsed.scheme.lower()
        default_port = 443 if scheme == "https" else 80
        host_display = f"[{hostname}]" if ":" in hostname else hostname
        netloc = host_display if port in {None, default_port} else f"{host_display}:{port}"
        path = parsed.path or "/"
        return urlunsplit((scheme, netloc, path, parsed.query, ""))

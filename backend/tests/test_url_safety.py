import pytest

from app.core.errors import SourceValidationError
from app.services.url_safety import URLSafetyValidator


def private_dns_resolver(host: str, port: int, **_kwargs) -> list[tuple]:
    return [(2, 1, 6, "", ("10.0.0.8", port))]


def test_url_validator_rejects_hostname_resolving_to_private_network() -> None:
    validator = URLSafetyValidator(resolver=private_dns_resolver)

    with pytest.raises(SourceValidationError) as error:
        validator.validate("https://internal.example/report")

    assert error.value.code == "unsafe_url"


def test_url_validator_rejects_embedded_credentials() -> None:
    validator = URLSafetyValidator(resolver=private_dns_resolver)

    with pytest.raises(SourceValidationError) as error:
        validator.validate("https://user:password@example.com/report")

    assert error.value.code == "unsafe_url"

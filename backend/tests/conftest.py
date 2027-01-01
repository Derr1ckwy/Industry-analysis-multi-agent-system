import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.url_safety import URLSafetyValidator  # noqa: E402


def public_dns_resolver(host: str, port: int, **_kwargs) -> list[tuple]:
    return [(2, 1, 6, "", ("93.184.216.34", port))]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    database_path = (tmp_path / "test.db").as_posix()
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{database_path}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "workflow_checkpoints.sqlite",
        cors_origins="http://testserver",
        max_upload_bytes=256,
        text_chunk_size=80,
        text_chunk_overlap=10,
    )
    application = create_app(settings)
    application.state.url_validator = URLSafetyValidator(resolver=public_dns_resolver)

    with TestClient(application) as test_client:
        yield test_client

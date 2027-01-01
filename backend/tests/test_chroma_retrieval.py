from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.database import Database
from app.domain.enums import SourceStatus, SourceType
from app.domain.models import ResearchTask, Source, SourceChunk
from app.graph.sales_agents import SalesEvidenceAgentSuite
from app.main import create_app
from app.services.embedding_client import EmbeddingProviderError
from app.services.evidence_retrieval import (
    ChromaEvidenceRetriever,
    create_evidence_retriever,
)


class FakeEmbeddingClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.extend(texts)
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        if any(term in text for term in ["新能源", "汽车", "销量", "充电"]):
            return [1.0, 0.0]
        return [0.0, 1.0]


class FailingEmbeddingClient(FakeEmbeddingClient):
    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingProviderError("Injected embedding failure")


def chroma_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite:///{(tmp_path / 'chroma.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        workflow_checkpoint_path=tmp_path / "checkpoint.sqlite",
        retrieval_backend="chroma",
        embedding_api_key="test-key",
        embedding_model="test-embedding",
        text_chunk_size=80,
        text_chunk_overlap=10,
    )


def add_source(database: Database, task_id: str, title: str, chunks: list[str]) -> str:
    with database.session() as session:
        source = Source(
            task_id=task_id,
            source_type=SourceType.FILE.value,
            title=title,
            processing_status=SourceStatus.READY.value,
        )
        session.add(source)
        session.flush()
        session.add_all(
            [
                SourceChunk(source_id=source.id, ordinal=ordinal, content=content)
                for ordinal, content in enumerate(chunks)
            ]
        )
        session.commit()
        return source.id


def test_chroma_persists_reuses_and_isolates_task_indexes(tmp_path: Path) -> None:
    settings = chroma_settings(tmp_path)
    database = Database(settings.database_url)
    database.create_schema()
    with database.session() as session:
        session.add_all(
            [
                ResearchTask(id="task-1", topic="新能源汽车销量"),
                ResearchTask(id="task-2", topic="另一任务"),
            ]
        )
        session.commit()
    first_source = add_source(
        database,
        "task-1",
        "汽车资料",
        ["新能源汽车销量保持增长", "餐饮行业会员数字化"],
    )
    second_source = add_source(database, "task-2", "其他资料", ["新能源汽车销量保持增长"])
    first_embeddings = FakeEmbeddingClient()
    retriever = create_evidence_retriever(settings, database.session_factory, first_embeddings)
    assert isinstance(retriever, ChromaEvidenceRetriever)

    results = retriever.search([first_source], "汽车销量", limit=1)

    assert len(results) == 1
    assert results[0]["source_id"] == first_source
    assert results[0]["quote"] == "新能源汽车销量保持增长"
    assert results[0]["retrieval_backend"] == "chroma"
    assert results[0]["score"] == 1.0
    assert retriever.search([second_source], "汽车销量", limit=1)[0]["source_id"] == second_source
    assert settings.chroma_path.exists()
    assert retriever.vector_index.collection.count() == 3
    with database.session() as session:
        chunks = session.query(SourceChunk).all()
        assert all(chunk.vector_ref for chunk in chunks)

    second_embeddings = FakeEmbeddingClient()
    restarted = create_evidence_retriever(settings, database.session_factory, second_embeddings)
    reused = restarted.search([first_source], "汽车销量", limit=1)
    isolated = restarted.search([second_source], "汽车销量", limit=1)

    assert reused[0]["source_id"] == first_source
    assert isolated[0]["source_id"] == second_source
    assert second_embeddings.calls == ["汽车销量", "汽车销量"]
    database.dispose()


def test_chroma_rebuild_restores_deleted_task_index(tmp_path: Path) -> None:
    settings = chroma_settings(tmp_path)
    database = Database(settings.database_url)
    database.create_schema()
    with database.session() as session:
        session.add(ResearchTask(id="task-1", topic="新能源汽车销量"))
        session.commit()
    source_id = add_source(database, "task-1", "汽车资料", ["充电基础设施不断完善"])
    retriever = create_evidence_retriever(settings, database.session_factory, FakeEmbeddingClient())
    assert retriever.search([source_id], "充电", limit=1)
    retriever.vector_index.collection.delete(where={"task_id": "task-1"})

    assert retriever.search([source_id], "充电", limit=1) == []
    indexed = retriever.rebuild("task-1")

    assert indexed == 1
    assert retriever.search([source_id], "充电", limit=1)[0]["source_id"] == source_id
    database.dispose()


def test_reprocessing_replaces_stale_source_vectors(tmp_path: Path) -> None:
    settings = chroma_settings(tmp_path)
    database = Database(settings.database_url)
    database.create_schema()
    with database.session() as session:
        session.add(ResearchTask(id="task-1", topic="新能源汽车销量"))
        session.commit()
    source_id = add_source(database, "task-1", "汽车资料", ["旧版网页内容"])
    retriever = create_evidence_retriever(settings, database.session_factory, FakeEmbeddingClient())
    assert retriever.search([source_id], "汽车", limit=1)
    with database.session() as session:
        session.query(SourceChunk).delete()
        session.add(SourceChunk(source_id=source_id, ordinal=0, content="新能源汽车充电新资料"))
        session.commit()

    results = retriever.search([source_id], "充电", limit=3)

    assert len(results) == 1
    assert results[0]["quote"] == "新能源汽车充电新资料"
    assert retriever.vector_index.collection.count() == 1
    database.dispose()


def test_embedding_failure_does_not_mark_chunks_indexed_and_can_retry(tmp_path: Path) -> None:
    settings = chroma_settings(tmp_path)
    database = Database(settings.database_url)
    database.create_schema()
    with database.session() as session:
        session.add(ResearchTask(id="task-1", topic="新能源汽车销量"))
        session.commit()
    source_id = add_source(database, "task-1", "汽车资料", ["新能源汽车销量保持增长"])
    failing = create_evidence_retriever(
        settings, database.session_factory, FailingEmbeddingClient()
    )

    with pytest.raises(EmbeddingProviderError):
        failing.search([source_id], "汽车", limit=1)
    with database.session() as session:
        assert session.query(SourceChunk).one().vector_ref is None

    recovered = create_evidence_retriever(settings, database.session_factory, FakeEmbeddingClient())
    assert recovered.search([source_id], "汽车", limit=1)
    database.dispose()


def test_semantic_retrieval_runs_through_real_workflow(tmp_path: Path) -> None:
    settings = chroma_settings(tmp_path)
    database = Database(settings.database_url)
    retriever = create_evidence_retriever(settings, database.session_factory, FakeEmbeddingClient())
    agents = SalesEvidenceAgentSuite(retriever, database.session_factory)

    with TestClient(create_app(settings, agents)) as client:
        task = client.post("/api/tasks", json={"topic": "语义检索工作流"}).json()
        source = client.post(
            f"/api/tasks/{task['id']}/sources/files",
            files={
                "file": (
                    "evidence.txt",
                    "新能源汽车充电基础设施资料用于解释市场背景。".encode(),
                    "text/plain",
                )
            },
        )
        assert source.status_code == 201
        assert client.post(f"/api/tasks/{task['id']}/start").status_code == 202
        runner = client.app.state.workflow_runner
        with runner.lock:
            future = runner.futures.get(task["id"])
        if future is not None:
            future.result(timeout=10)
        workflow = client.get(f"/api/tasks/{task['id']}/workflow").json()

    assert workflow["status"] == "waiting_human"
    assert workflow["evidence_items"][0]["retrieval_backend"] == "chroma"
    assert workflow["citation_review"]["passed"] is True
    database.dispose()


def test_lexical_reindex_endpoint_is_explicit(client: TestClient) -> None:
    task = client.post("/api/tasks", json={"topic": "词项检索"}).json()

    response = client.post(f"/api/tasks/{task['id']}/sources/reindex")

    assert response.status_code == 200
    assert response.json() == {
        "backend": "lexical",
        "indexed_chunks": 0,
        "message": "当前使用词项检索，无需重建向量索引。",
    }

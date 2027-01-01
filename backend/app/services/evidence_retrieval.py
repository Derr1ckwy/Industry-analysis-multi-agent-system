import re
from threading import RLock
from typing import Any

from app.core.config import Settings
from app.repositories.source_repository import SourceRepository
from app.services.embedding_client import EmbeddingClient, create_embedding_client
from app.services.vector_index import ChromaVectorIndex

LATIN_TERM = re.compile(r"[a-z0-9]+")
CHINESE_SEQUENCE = re.compile(r"[\u4e00-\u9fff]+")


def extract_search_terms(text: str) -> set[str]:
    normalized = text.lower()
    terms = {term for term in LATIN_TERM.findall(normalized) if len(term) > 1}
    for sequence in CHINESE_SEQUENCE.findall(normalized):
        if len(sequence) == 1:
            terms.add(sequence)
        else:
            terms.update(sequence[index : index + 2] for index in range(len(sequence) - 1))
    return terms


class SQLAlchemyEvidenceRetriever:
    """Ranks ready source chunks without requiring an embedding service."""

    backend = "lexical"

    def __init__(self, session_factory) -> None:
        self.session_factory = session_factory

    def search(
        self,
        source_ids: list[str],
        query: str,
        *,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        query_terms = extract_search_terms(query)
        with self.session_factory() as session:
            rows = SourceRepository(session).list_searchable_chunks(source_ids)

        ranked: list[tuple[float, int, dict[str, Any]]] = []
        for index, (chunk, source) in enumerate(rows):
            content_terms = extract_search_terms(chunk.content)
            overlap = len(query_terms & content_terms)
            score = overlap / max(len(query_terms), 1)
            ranked.append(
                (
                    score,
                    index,
                    {
                        "source_id": source.id,
                        "chunk_id": chunk.id,
                        "source_title": source.title,
                        "source_type": source.source_type,
                        "url": source.url,
                        "ordinal": chunk.ordinal,
                        "page_no": chunk.page_no,
                        "quote": self._excerpt(chunk.content),
                        "score": round(score, 4),
                    },
                )
            )

        ranked.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in ranked[: max(limit, 0)]]

    @staticmethod
    def _excerpt(content: str, limit: int = 500) -> str:
        normalized = " ".join(content.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit].rstrip()}..."


class ChromaEvidenceRetriever(SQLAlchemyEvidenceRetriever):
    backend = "chroma"

    def __init__(self, session_factory, vector_index: ChromaVectorIndex) -> None:
        super().__init__(session_factory)
        self.vector_index = vector_index
        self.lock = RLock()

    def search(
        self,
        source_ids: list[str],
        query: str,
        *,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        source_ids = list(dict.fromkeys(source_ids))
        if not source_ids or limit <= 0:
            return []
        rows = self._ensure_index(source_ids)
        task_ids = {source.task_id for _, source in rows}
        if len(task_ids) != 1:
            return []
        task_id = task_ids.pop()
        with self.lock:
            matches = self.vector_index.search(task_id, source_ids, query, limit)
        rows_by_chunk = {chunk.id: (chunk, source) for chunk, source in rows}
        results: list[dict[str, Any]] = []
        for chunk_id, distance in matches:
            row = rows_by_chunk.get(chunk_id)
            if row is None:
                continue
            chunk, source = row
            results.append(
                {
                    "source_id": source.id,
                    "chunk_id": chunk.id,
                    "source_title": source.title,
                    "source_type": source.source_type,
                    "url": source.url,
                    "ordinal": chunk.ordinal,
                    "page_no": chunk.page_no,
                    "quote": self._excerpt(chunk.content),
                    "score": round(max(0.0, 1.0 - distance), 4),
                    "retrieval_backend": self.backend,
                }
            )
        return results[:limit]

    def rebuild(self, task_id: str) -> int:
        with self.lock:
            with self.session_factory() as session:
                repository = SourceRepository(session)
                source_ids = [source.id for source in repository.list_ready_sources(task_id)]
                rows = repository.list_searchable_chunks(source_ids)
                for chunk, _ in rows:
                    chunk.vector_ref = None
                session.commit()
            self.vector_index.delete_task(task_id)
        if source_ids:
            rows = self._ensure_index(source_ids)
            return len(rows)
        return 0

    def _ensure_index(self, source_ids: list[str]):
        with self.lock:
            with self.session_factory() as session:
                rows = SourceRepository(session).list_searchable_chunks(source_ids)
                pending = [
                    (chunk, source)
                    for chunk, source in rows
                    if chunk.vector_ref != self.vector_index.vector_ref(chunk.id)
                ]
            if not pending:
                return rows
            task_ids = {source.task_id for _, source in pending}
            if len(task_ids) != 1:
                raise ValueError("Semantic indexing requires sources from one task")
            task_id = task_ids.pop()
            pending_source_ids = {source.id for _, source in pending}
            for source_id in pending_source_ids:
                source_rows = [row for row in rows if row[1].id == source_id]
                self.vector_index.delete_source(source_id)
                self.vector_index.upsert(
                    task_id,
                    [
                        {
                            "chunk_id": chunk.id,
                            "source_id": source.id,
                            "content": chunk.content,
                        }
                        for chunk, source in source_rows
                    ],
                )
            with self.session_factory() as session:
                updated_rows = SourceRepository(session).list_searchable_chunks(source_ids)
                for chunk, source in updated_rows:
                    if source.id in pending_source_ids:
                        chunk.vector_ref = self.vector_index.vector_ref(chunk.id)
                session.commit()
            return rows


def create_evidence_retriever(
    settings: Settings,
    session_factory,
    embedding_client: EmbeddingClient | None = None,
):
    if settings.retrieval_backend == "lexical":
        return SQLAlchemyEvidenceRetriever(session_factory)
    client = embedding_client or create_embedding_client(settings)
    return ChromaEvidenceRetriever(
        session_factory,
        ChromaVectorIndex(settings, client),
    )

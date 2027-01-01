from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.domain.enums import SourceStatus
from app.domain.models import Source, SourceChunk


class SourceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, source: Source) -> Source:
        self.session.add(source)
        return source

    def add_chunks(self, chunks: list[SourceChunk]) -> None:
        self.session.add_all(chunks)

    def find_by_hash(self, task_id: str, content_hash: str) -> Source | None:
        statement = select(Source).where(
            Source.task_id == task_id,
            Source.content_hash == content_hash,
        )
        return self.session.scalar(statement)

    def find_by_url(self, task_id: str, url: str) -> Source | None:
        statement = select(Source).where(
            Source.task_id == task_id,
            Source.url == url,
        )
        return self.session.scalar(statement)

    def list_sources(self, task_id: str) -> list[Source]:
        statement = (
            select(Source)
            .where(Source.task_id == task_id)
            .order_by(Source.created_at.asc())
        )
        return list(self.session.scalars(statement))

    def list_ready_sources(self, task_id: str) -> list[Source]:
        statement = (
            select(Source)
            .where(
                Source.task_id == task_id,
                Source.processing_status == SourceStatus.READY.value,
            )
            .order_by(Source.created_at.asc())
        )
        return list(self.session.scalars(statement))

    def get_for_task(self, task_id: str, source_id: str) -> Source | None:
        statement = select(Source).where(
            Source.id == source_id,
            Source.task_id == task_id,
        )
        return self.session.scalar(statement)

    def list_chunks(self, source_id: str) -> list[SourceChunk]:
        statement = (
            select(SourceChunk)
            .where(SourceChunk.source_id == source_id)
            .order_by(SourceChunk.ordinal)
        )
        return list(self.session.scalars(statement))

    def delete_chunks(self, source_id: str) -> None:
        self.session.execute(delete(SourceChunk).where(SourceChunk.source_id == source_id))

    def list_searchable_chunks(
        self, source_ids: list[str]
    ) -> list[tuple[SourceChunk, Source]]:
        if not source_ids:
            return []
        statement = (
            select(SourceChunk, Source)
            .join(Source, Source.id == SourceChunk.source_id)
            .where(
                SourceChunk.source_id.in_(source_ids),
                Source.processing_status == SourceStatus.READY.value,
            )
            .order_by(Source.created_at, SourceChunk.ordinal)
        )
        return [(row.SourceChunk, row.Source) for row in self.session.execute(statement)]

    def chunk_count(self, source_id: str) -> int:
        statement = select(func.count()).select_from(SourceChunk).where(
            SourceChunk.source_id == source_id
        )
        return int(self.session.scalar(statement) or 0)

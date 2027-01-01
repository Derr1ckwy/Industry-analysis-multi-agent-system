from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    DuplicateSourceError,
    ResourceNotFoundError,
    SourceOperationError,
    SourceProcessingError,
    SourceValidationError,
)
from app.domain.enums import SourceStatus, SourceType, TaskStatus
from app.domain.models import Source, SourceChunk
from app.repositories.source_repository import SourceRepository
from app.repositories.task_repository import TaskRepository
from app.services.document_ingestion import DocumentIngestionService
from app.services.task_service import TaskService
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher


class SourceService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        url_validator: URLSafetyValidator,
        web_fetcher: SafeWebFetcher | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.url_validator = url_validator
        self.web_fetcher = web_fetcher
        self.repository = SourceRepository(session)
        self.task_repository = TaskRepository(session)
        self.ingestion = DocumentIngestionService(settings)

    def add_file(
        self,
        *,
        task_id: str,
        filename: str,
        content_type: str | None,
        stream,
        title: str | None,
        source_url: str | None = None,
        published_at: str | None = None,
    ) -> tuple[Source, int]:
        task = self._get_mutable_task(task_id)
        source_id = str(uuid4())
        document = self.ingestion.ingest(
            task_id=task_id,
            source_id=source_id,
            filename=filename,
            content_type=content_type,
            stream=stream,
        )

        duplicate = self.repository.find_by_hash(task_id, document.content_hash)
        if duplicate is not None:
            self.ingestion.delete(document.relative_path)
            raise DuplicateSourceError(
                f"The same file content already exists as source '{duplicate.id}'"
            )

        source = Source(
            id=source_id,
            task_id=task_id,
            source_type=SourceType.FILE.value,
            title=(title or Path(document.original_filename).stem).strip()[:500],
            url=source_url,
            file_path=document.relative_path,
            content_hash=document.content_hash,
            processing_status=SourceStatus.READY.value,
            source_metadata={
                "original_filename": document.original_filename,
                "size_bytes": document.size_bytes,
                "mime_type": document.mime_type,
                "collection_url": source_url,
                "published_at": published_at,
            },
        )
        chunks = [
            SourceChunk(
                source_id=source_id,
                ordinal=chunk.ordinal,
                content=chunk.content,
                page_no=chunk.page_no,
            )
            for chunk in document.chunks
        ]

        try:
            self.repository.add(source)
            self.repository.add_chunks(chunks)
            self.task_repository.add_event(
                task_id=task.id,
                event_type="source.added",
                message="Local document added",
                payload={
                    "source_id": source.id,
                    "source_type": source.source_type,
                    "chunk_count": len(chunks),
                },
            )
            self.session.commit()
            self.session.refresh(source)
        except Exception:
            self.session.rollback()
            self.ingestion.delete(document.relative_path)
            raise
        return source, len(chunks)

    def add_url(self, *, task_id: str, raw_url: str, title: str | None) -> Source:
        task = self._get_mutable_task(task_id)
        normalized_url = self.url_validator.validate(raw_url)
        duplicate = self.repository.find_by_url(task_id, normalized_url)
        if duplicate is not None:
            raise DuplicateSourceError(f"The URL already exists as source '{duplicate.id}'")

        source = Source(
            task_id=task_id,
            source_type=SourceType.URL.value,
            title=(title or urlsplit(normalized_url).hostname or normalized_url)[:500],
            url=normalized_url,
            processing_status=SourceStatus.PENDING.value,
            source_metadata={"title_provided": bool(title)},
        )
        self.repository.add(source)
        self.session.flush()
        self.task_repository.add_event(
            task_id=task.id,
            event_type="source.added",
            message="Web source added",
            payload={"source_id": source.id, "source_type": source.source_type},
        )
        self.session.commit()
        self.session.refresh(source)
        return source

    def list_sources(self, task_id: str) -> list[tuple[Source, int]]:
        TaskService(self.session).get_task(task_id)
        return [
            (source, self.repository.chunk_count(source.id))
            for source in self.repository.list_sources(task_id)
        ]

    def list_chunks(self, task_id: str, source_id: str) -> list[SourceChunk]:
        TaskService(self.session).get_task(task_id)
        source = self.repository.get_for_task(task_id, source_id)
        if source is None:
            raise ResourceNotFoundError("source", source_id)
        return self.repository.list_chunks(source.id)

    def process_url(self, task_id: str, source_id: str) -> tuple[Source, int]:
        task = self._get_mutable_task(task_id)
        source = self.repository.get_for_task(task_id, source_id)
        if source is None:
            raise ResourceNotFoundError("source", source_id)
        if source.source_type != SourceType.URL.value or not source.url:
            raise SourceValidationError("invalid_source_type", "Only URL sources can be fetched")
        if source.processing_status not in {
            SourceStatus.PENDING.value,
            SourceStatus.FAILED.value,
        }:
            raise SourceProcessingError(source.processing_status)
        if self.web_fetcher is None:
            raise RuntimeError("Web fetcher is not configured")

        source.processing_status = SourceStatus.PROCESSING.value
        self.task_repository.add_event(
            task_id=task.id,
            event_type="source.processing",
            message="Web source processing started",
            payload={"source_id": source.id},
        )
        self.session.commit()

        try:
            document = self.web_fetcher.fetch(source.url)
            chunks = self.ingestion.split_text(document.text)
            if not chunks:
                raise SourceValidationError(
                    "empty_web_page", "Web page did not contain readable text"
                )
            content_hash = sha256(document.text.encode()).hexdigest()
            duplicate = self.repository.find_by_hash(task_id, content_hash)
            if duplicate is not None and duplicate.id != source.id:
                raise DuplicateSourceError(
                    f"The same web content already exists as source '{duplicate.id}'"
                )

            metadata = dict(source.source_metadata or {})
            metadata.update(
                {
                    "original_url": source.url,
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "size_bytes": document.size_bytes,
                    "mime_type": document.content_type,
                    "redirect_count": document.redirect_count,
                }
            )
            source.url = document.final_url
            if document.title and not metadata.get("title_provided"):
                source.title = document.title[:500]
            source.content_hash = content_hash
            source.processing_status = SourceStatus.READY.value
            source.source_metadata = metadata
            self.repository.delete_chunks(source.id)
            self.repository.add_chunks(
                [
                    SourceChunk(
                        source_id=source.id,
                        ordinal=chunk.ordinal,
                        content=chunk.content,
                        page_no=None,
                    )
                    for chunk in chunks
                ]
            )
            self.task_repository.add_event(
                task_id=task.id,
                event_type="source.ready",
                message="Web source processed",
                payload={"source_id": source.id, "chunk_count": len(chunks)},
            )
            self.session.commit()
            self.session.refresh(source)
            return source, len(chunks)
        except Exception as exc:
            self.session.rollback()
            failed_source = self.repository.get_for_task(task_id, source_id)
            if failed_source is not None:
                failed_source.processing_status = SourceStatus.FAILED.value
                metadata = dict(failed_source.source_metadata or {})
                metadata["last_error"] = str(exc)[:500]
                failed_source.source_metadata = metadata
                self.task_repository.add_event(
                    task_id=task.id,
                    event_type="source.failed",
                    message="Web source processing failed",
                    payload={"source_id": source_id, "error_type": type(exc).__name__},
                )
                self.session.commit()
            raise

    def _get_mutable_task(self, task_id: str):
        task = TaskService(self.session).get_task(task_id)
        if task.status not in {TaskStatus.CREATED.value, TaskStatus.FAILED.value}:
            raise SourceOperationError(task.status)
        return task

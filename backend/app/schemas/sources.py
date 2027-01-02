from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import SourceStatus, SourceType
from app.domain.models import Source, SourceChunk


class URLSourceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    url: str = Field(min_length=8, max_length=2048)
    title: str | None = Field(default=None, max_length=500)


class SourceRead(BaseModel):
    id: str
    task_id: str
    source_type: SourceType
    title: str
    url: str | None
    original_filename: str | None
    content_hash: str | None
    processing_status: SourceStatus
    size_bytes: int | None
    mime_type: str | None
    chunk_count: int
    published_at: str | None = None
    created_at: datetime

    @classmethod
    def from_entity(cls, source: Source, *, chunk_count: int) -> "SourceRead":
        metadata = source.source_metadata or {}
        return cls(
            id=source.id,
            task_id=source.task_id,
            source_type=SourceType(source.source_type),
            title=source.title,
            url=source.url,
            original_filename=metadata.get("original_filename"),
            content_hash=source.content_hash,
            processing_status=SourceStatus(source.processing_status),
            size_bytes=metadata.get("size_bytes"),
            mime_type=metadata.get("mime_type"),
            published_at=metadata.get("published_at"),
            chunk_count=chunk_count,
            created_at=source.created_at,
        )


class SourceIndexRead(BaseModel):
    backend: str
    indexed_chunks: int
    message: str


class SourceChunkRead(BaseModel):
    id: str
    source_id: str
    ordinal: int
    content: str
    page_no: int | None

    @classmethod
    def from_entity(cls, chunk: SourceChunk) -> "SourceChunkRead":
        return cls(
            id=chunk.id,
            source_id=chunk.source_id,
            ordinal=chunk.ordinal,
            content=chunk.content,
            page_no=chunk.page_no,
        )

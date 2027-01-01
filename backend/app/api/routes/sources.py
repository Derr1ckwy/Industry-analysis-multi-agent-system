from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_app_settings,
    get_session,
    get_url_validator,
    get_web_fetcher,
)
from app.core.config import Settings
from app.schemas.sources import SourceChunkRead, SourceRead, URLSourceCreate
from app.services.source_service import SourceService
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher

router = APIRouter(prefix="/tasks/{task_id}/sources", tags=["sources"])


@router.post(
    "/files",
    response_model=SourceRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_source_file(
    task_id: str,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=500),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    url_validator: URLSafetyValidator = Depends(get_url_validator),
) -> SourceRead:
    source, chunk_count = SourceService(session, settings, url_validator).add_file(
        task_id=task_id,
        filename=file.filename or "upload",
        content_type=file.content_type,
        stream=file.file,
        title=title,
    )
    return SourceRead.from_entity(source, chunk_count=chunk_count)


@router.post(
    "/urls",
    response_model=SourceRead,
    status_code=status.HTTP_201_CREATED,
)
def add_source_url(
    task_id: str,
    request: URLSourceCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    url_validator: URLSafetyValidator = Depends(get_url_validator),
) -> SourceRead:
    source = SourceService(session, settings, url_validator).add_url(
        task_id=task_id,
        raw_url=request.url,
        title=request.title,
    )
    return SourceRead.from_entity(source, chunk_count=0)


@router.get("", response_model=list[SourceRead])
def list_sources(
    task_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    url_validator: URLSafetyValidator = Depends(get_url_validator),
) -> list[SourceRead]:
    sources = SourceService(session, settings, url_validator).list_sources(task_id)
    return [
        SourceRead.from_entity(source, chunk_count=chunk_count)
        for source, chunk_count in sources
    ]


@router.get("/{source_id}/chunks", response_model=list[SourceChunkRead])
def list_source_chunks(
    task_id: str,
    source_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    url_validator: URLSafetyValidator = Depends(get_url_validator),
) -> list[SourceChunkRead]:
    chunks = SourceService(session, settings, url_validator).list_chunks(task_id, source_id)
    return [SourceChunkRead.from_entity(chunk) for chunk in chunks]


@router.post("/{source_id}/process", response_model=SourceRead)
def process_url_source(
    task_id: str,
    source_id: str,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    url_validator: URLSafetyValidator = Depends(get_url_validator),
    web_fetcher: SafeWebFetcher = Depends(get_web_fetcher),
) -> SourceRead:
    source, chunk_count = SourceService(
        session,
        settings,
        url_validator,
        web_fetcher,
    ).process_url(task_id, source_id)
    return SourceRead.from_entity(source, chunk_count=chunk_count)

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.dependencies import get_app_settings, get_session
from app.core.config import Settings

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    environment: str
    database: Literal["ok"]


@router.get("/health", response_model=HealthResponse)
def health_check(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> HealthResponse:
    session.execute(text("SELECT 1"))
    return HealthResponse(
        status="ok",
        version=settings.app_version,
        environment=settings.environment,
        database="ok",
    )

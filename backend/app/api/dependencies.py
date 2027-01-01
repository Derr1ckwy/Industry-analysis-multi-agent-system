from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.database.session() as session:
        yield session


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_url_validator(request: Request) -> URLSafetyValidator:
    return request.app.state.url_validator


def get_workflow_graph(request: Request):
    return request.app.state.workflow_graph


def get_web_fetcher(request: Request) -> SafeWebFetcher:
    return request.app.state.web_fetcher


def get_workflow_runner(request: Request):
    return request.app.state.workflow_runner


def get_sales_collector(request: Request):
    return request.app.state.sales_collector

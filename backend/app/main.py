from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import DomainError
from app.db.database import Database
from app.graph.agents import ResearchAgentSuite
from app.graph.checkpoint import create_workflow_checkpointer
from app.graph.sales_agents import SalesEvidenceAgentSuite, SalesModelBackedAgentSuite
from app.services.evidence_retrieval import create_evidence_retriever
from app.services.model_client import create_model_client
from app.services.public_sales import PublicSalesCollector
from app.services.url_safety import URLSafetyValidator
from app.services.web_ingestion import SafeWebFetcher
from app.services.workflow_runner import WorkflowRunner


def create_app(
    settings: Settings | None = None,
    agent_suite: ResearchAgentSuite | None = None,
    sales_collector=None,
) -> FastAPI:
    app_settings = settings or get_settings()
    database = Database(app_settings.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        app_settings.storage_dir.mkdir(parents=True, exist_ok=True)
        database.create_schema()
        checkpointer, checkpoint_connection = create_workflow_checkpointer(
            app_settings.workflow_checkpoint_path
        )
        configured_agents = agent_suite
        if configured_agents is None:
            retriever = create_evidence_retriever(app_settings, database.session_factory)
            model_client = create_model_client(app_settings)
            configured_agents = (
                SalesModelBackedAgentSuite(
                    retriever,
                    database.session_factory,
                    model_client,
                    section_max_tokens=app_settings.model_section_max_tokens,
                    editor_max_tokens=app_settings.model_editor_max_tokens,
                )
                if model_client is not None
                else SalesEvidenceAgentSuite(retriever, database.session_factory)
            )
        runner = WorkflowRunner(database, configured_agents, checkpointer, app_settings)
        application.state.workflow_runner = runner
        application.state.workflow_graph = runner.graph
        try:
            runner.recover_interrupted()
            yield
        finally:
            await run_in_threadpool(runner.shutdown)
            if checkpoint_connection is not None:
                checkpoint_connection.close()
            database.dispose()

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        debug=app_settings.debug,
        lifespan=lifespan,
    )
    application.state.settings = app_settings
    application.state.database = database
    application.state.url_validator = URLSafetyValidator()
    application.state.web_fetcher = SafeWebFetcher(app_settings, application.state.url_validator)
    application.state.sales_collector = sales_collector or PublicSalesCollector(
        app_settings,
        database.session_factory,
        application.state.url_validator,
        application.state.web_fetcher,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_request_id(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @application.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )

    application.include_router(api_router, prefix=app_settings.api_prefix)
    return application


app = create_app()

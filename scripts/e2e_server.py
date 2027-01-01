"""Isolated offline server for browser acceptance; never opens the user's databases."""

import io
import sys
import time
from pathlib import Path
from uuid import uuid4

import uvicorn
from acceptance_fixtures import FixtureWebSession, fixture_dns

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.graph.sales_agents import SalesEvidenceAgentSuite  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.evidence_retrieval import SQLAlchemyEvidenceRetriever  # noqa: E402
from app.services.sales_analysis import SalesAnalysisService  # noqa: E402
from app.services.url_safety import URLSafetyValidator  # noqa: E402
from app.services.web_ingestion import SafeWebFetcher  # noqa: E402


class BrowserTestAgents(SalesEvidenceAgentSuite):
    """Explicit test scenarios for cancellation and a recoverable drafting error."""

    def __init__(self):
        self.application = None
        self.failed_once: set[str] = set()

    def research(self, state):
        retriever = SQLAlchemyEvidenceRetriever(self.application.state.database.session_factory)
        return SalesEvidenceAgentSuite(
            retriever, self.application.state.database.session_factory
        ).research(state)

    def write(self, state):
        if state["topic"].startswith("恢复测试") and state["task_id"] not in self.failed_once:
            self.failed_once.add(state["task_id"])
            raise RuntimeError("Injected browser acceptance failure")
        if state["topic"].startswith("取消测试"):
            time.sleep(1)
        return super().write(state)


class FixtureSalesCollector:
    def __init__(self, application):
        self.application = application

    def collect(self, task_id: str):
        rows = [
            ("2024-01", "8"),
            ("2024-02", "7"),
            ("2024-03", "10"),
            ("2025-01", "9"),
            ("2025-02", "8"),
            ("2025-03", "12"),
        ]
        lines = ["month,object,caliber,sales,unit,source_url,published_at"]
        for month, sales in rows:
            lines.append(
                f"{month},中国新能源汽车,批发销量（含出口）,{sales},万辆,"
                f"https://fixture.example/sales/{month},2025-04-10"
            )
        with self.application.state.database.session() as session:
            batch, records, metrics = SalesAnalysisService(
                session, self.application.state.settings
            ).import_csv(
                task_id=task_id,
                filename="fixture-public-sales.csv",
                content_type="text/csv",
                stream=io.BytesIO("\n".join(lines).encode("utf-8")),
                collection={
                    "mode": "caam_crawl",
                    "collected_records": 0,
                    "warnings": [],
                    "sources": ["https://fixture.example/sales/2025-03"],
                },
            )
        return {
            "batch": batch,
            "records": records,
            "metrics": metrics,
            "collection": {
                "mode": "caam_crawl",
                "collected_records": len(records),
                "warnings": [],
                "sources": ["https://fixture.example/sales/2025-03"],
            },
        }


def main():
    storage = PROJECT_ROOT / "data" / "e2e" / str(uuid4())
    storage.mkdir(parents=True, exist_ok=True)
    agents = BrowserTestAgents()
    application = create_app(
        Settings(
            _env_file=None,
            environment="e2e",
            model_provider="offline",
            database_url=f"sqlite:///{(storage / 'research.db').as_posix()}",
            storage_dir=storage,
            workflow_checkpoint_path=storage / "checkpoints.sqlite",
            sse_poll_interval_seconds=0.05,
            sse_heartbeat_seconds=1,
        ),
        agent_suite=agents,
    )
    validator = URLSafetyValidator(resolver=fixture_dns)
    application.state.url_validator = validator
    application.state.web_fetcher = SafeWebFetcher(
        application.state.settings, validator, FixtureWebSession()
    )
    agents.application = application
    application.state.sales_collector = FixtureSalesCollector(application)
    uvicorn.run(application, host="127.0.0.1", port=8002, log_level="warning")


if __name__ == "__main__":
    main()

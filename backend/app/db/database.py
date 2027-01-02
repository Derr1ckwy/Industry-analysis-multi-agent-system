from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base

SCHEMA_VERSION = "0004_topic_metrics"


class Database:
    """Owns the SQLAlchemy engine and session factory for one application."""

    def __init__(self, database_url: str) -> None:
        engine_kwargs: dict = {"pool_pre_ping": True}

        if database_url.startswith("sqlite"):
            engine_kwargs["connect_args"] = {"check_same_thread": False}
            if database_url in {"sqlite://", "sqlite:///:memory:"}:
                engine_kwargs["poolclass"] = StaticPool

        self.engine = create_engine(database_url, **engine_kwargs)
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

        if database_url.startswith("sqlite"):
            self._enable_sqlite_foreign_keys(self.engine)

    @staticmethod
    def _enable_sqlite_foreign_keys(engine: Engine) -> None:
        @event.listens_for(engine, "connect")
        def set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    def create_schema(self) -> None:
        from app.domain import models  # noqa: F401

        Base.metadata.create_all(self.engine)
        self._apply_additive_migrations()

    def _apply_additive_migrations(self) -> None:
        if self.engine.dialect.name != "sqlite":
            return
        additions = {
            "research_tasks": {
                "report_month": "VARCHAR(7)",
                "statistical_object": "VARCHAR(100) NOT NULL DEFAULT '中国新能源汽车'",
                "statistical_caliber": "VARCHAR(100) NOT NULL DEFAULT '批发销量（含出口）'",
            },
            "report_versions": {
                "sales_batch_id": "VARCHAR(36)",
                "trend_chart_path": "TEXT",
            },
            "sales_data_batches": {
                "collection_metadata": "JSON NOT NULL DEFAULT '{}'",
            },
            "report_evidence_snapshots": {
                "sales_metrics": "JSON NOT NULL DEFAULT '[]'",
                "sales_trend": "JSON NOT NULL DEFAULT '[]'",
                "topic_metrics": "JSON NOT NULL DEFAULT '[]'",
            },
        }
        inspector = inspect(self.engine)
        with self.engine.begin() as connection:
            for table, columns in additions.items():
                existing = {column["name"] for column in inspector.get_columns(table)}
                for column, definition in columns.items():
                    if column not in existing:
                        connection.execute(
                            text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                        )

            connection.execute(
                text(
                    "INSERT OR REPLACE INTO schema_migrations (version, applied_at) "
                    "VALUES (:version, CURRENT_TIMESTAMP)"
                ),
                {"version": SCHEMA_VERSION},
            )

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()

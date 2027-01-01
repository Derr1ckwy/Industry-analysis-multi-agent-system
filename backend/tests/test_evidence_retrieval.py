from pathlib import Path

from app.core.config import Settings
from app.db.database import Database
from app.domain.enums import SourceStatus, SourceType
from app.domain.models import ResearchTask, Source, SourceChunk
from app.services.evidence_retrieval import (
    SQLAlchemyEvidenceRetriever,
    extract_search_terms,
)


def test_extract_search_terms_supports_chinese_and_latin() -> None:
    terms = extract_search_terms("工业机器人 AI Platform")

    assert "工业" in terms
    assert "机器人" not in terms
    assert "机器" in terms
    assert "ai" in terms
    assert "platform" in terms


def test_retriever_ranks_relevant_ready_chunks_and_ignores_pending(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'evidence.db').as_posix()}",
        storage_dir=tmp_path,
        workflow_checkpoint_path=tmp_path / "workflow.sqlite",
    )
    database = Database(settings.database_url)
    database.create_schema()

    with database.session() as session:
        session.add(ResearchTask(id="task-1", topic="工业机器人市场"))
        ready = Source(
            task_id="task-1",
            source_type=SourceType.FILE.value,
            title="机器人报告",
            processing_status=SourceStatus.READY.value,
        )
        pending = Source(
            task_id="task-1",
            source_type=SourceType.URL.value,
            title="待抓取网页",
            processing_status=SourceStatus.PENDING.value,
        )
        session.add_all([ready, pending])
        session.flush()
        session.add_all(
            [
                SourceChunk(
                    source_id=ready.id,
                    ordinal=0,
                    content="工业机器人在汽车制造场景保持较高渗透率。",
                ),
                SourceChunk(
                    source_id=ready.id,
                    ordinal=1,
                    content="餐饮行业正在探索数字化会员系统。",
                ),
                SourceChunk(
                    source_id=pending.id,
                    ordinal=0,
                    content="工业机器人待抓取内容不应进入结果。",
                ),
            ]
        )
        session.commit()
        source_ids = [ready.id, pending.id]

    results = SQLAlchemyEvidenceRetriever(database.session_factory).search(
        source_ids,
        "工业机器人市场",
        limit=5,
    )

    assert [result["ordinal"] for result in results] == [0, 1]
    assert results[0]["score"] > results[1]["score"]
    assert all(result["source_title"] == "机器人报告" for result in results)
    database.dispose()

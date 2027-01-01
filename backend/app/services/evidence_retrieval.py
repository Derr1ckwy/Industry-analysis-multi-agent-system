import re
from typing import Any

from app.repositories.source_repository import SourceRepository

LATIN_TERM = re.compile(r"[a-z0-9]+")
CHINESE_SEQUENCE = re.compile(r"[\u4e00-\u9fff]+")


def extract_search_terms(text: str) -> set[str]:
    normalized = text.lower()
    terms = {term for term in LATIN_TERM.findall(normalized) if len(term) > 1}
    for sequence in CHINESE_SEQUENCE.findall(normalized):
        if len(sequence) == 1:
            terms.add(sequence)
        else:
            terms.update(sequence[index : index + 2] for index in range(len(sequence) - 1))
    return terms


class SQLAlchemyEvidenceRetriever:
    """Ranks ready source chunks without requiring an embedding service."""

    def __init__(self, session_factory) -> None:
        self.session_factory = session_factory

    def search(
        self,
        source_ids: list[str],
        query: str,
        *,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        query_terms = extract_search_terms(query)
        with self.session_factory() as session:
            rows = SourceRepository(session).list_searchable_chunks(source_ids)

        ranked: list[tuple[float, int, dict[str, Any]]] = []
        for index, (chunk, source) in enumerate(rows):
            content_terms = extract_search_terms(chunk.content)
            overlap = len(query_terms & content_terms)
            score = overlap / max(len(query_terms), 1)
            ranked.append(
                (
                    score,
                    index,
                    {
                        "source_id": source.id,
                        "chunk_id": chunk.id,
                        "source_title": source.title,
                        "source_type": source.source_type,
                        "url": source.url,
                        "ordinal": chunk.ordinal,
                        "page_no": chunk.page_no,
                        "quote": self._excerpt(chunk.content),
                        "score": round(score, 4),
                    },
                )
            )

        ranked.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in ranked[: max(limit, 0)]]

    @staticmethod
    def _excerpt(content: str, limit: int = 500) -> str:
        normalized = " ".join(content.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit].rstrip()}..."

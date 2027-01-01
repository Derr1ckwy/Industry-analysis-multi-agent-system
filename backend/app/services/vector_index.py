import re
from hashlib import sha256
from typing import Any

from app.core.config import Settings
from app.services.embedding_client import EmbeddingClient


class VectorIndexError(RuntimeError):
    pass


class ChromaVectorIndex:
    def __init__(self, settings: Settings, embedding_client: EmbeddingClient) -> None:
        import chromadb

        self.settings = settings
        self.embedding_client = embedding_client
        model = settings.embedding_model
        safe_model = re.sub(r"[^a-zA-Z0-9_-]", "_", model)[:40]
        self.collection_name = f"evidence_{safe_model}_{sha256(model.encode()).hexdigest()[:8]}"
        path = settings.chroma_path
        path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine", "embedding_model": model},
            embedding_function=None,
        )

    def vector_ref(self, chunk_id: str) -> str:
        return f"{self.collection_name}:{chunk_id}"

    def upsert(self, task_id: str, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        embeddings = self.embedding_client.embed([item["content"] for item in items])
        if len(embeddings) != len(items):
            raise VectorIndexError("Embedding count does not match source chunks")
        try:
            self.collection.upsert(
                ids=[item["chunk_id"] for item in items],
                embeddings=embeddings,
                documents=[item["content"] for item in items],
                metadatas=[
                    {
                        "task_id": task_id,
                        "source_id": item["source_id"],
                        "chunk_id": item["chunk_id"],
                        "content_hash": sha256(item["content"].encode()).hexdigest(),
                    }
                    for item in items
                ],
            )
        except Exception as exc:
            raise VectorIndexError("Could not persist the Chroma index") from exc

    def search(
        self, task_id: str, source_ids: list[str], query: str, limit: int
    ) -> list[tuple[str, float]]:
        if not source_ids or limit <= 0:
            return []
        embedding = self.embedding_client.embed([query])[0]
        try:
            result = self.collection.query(
                query_embeddings=[embedding],
                where={"$and": [{"task_id": task_id}, {"source_id": {"$in": source_ids}}]},
                n_results=limit,
                include=["distances"],
            )
        except Exception as exc:
            raise VectorIndexError("Chroma semantic search failed") from exc
        ids = (result.get("ids") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        return [
            (str(chunk_id), float(distance))
            for chunk_id, distance in zip(ids, distances, strict=True)
        ]

    def delete_source(self, source_id: str) -> None:
        try:
            self.collection.delete(where={"source_id": source_id})
        except Exception as exc:
            raise VectorIndexError("Could not clear the source Chroma index") from exc

    def delete_task(self, task_id: str) -> None:
        try:
            self.collection.delete(where={"task_id": task_id})
        except Exception as exc:
            raise VectorIndexError("Could not clear the task Chroma index") from exc

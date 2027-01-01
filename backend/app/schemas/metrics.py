from datetime import datetime

from pydantic import BaseModel

from app.domain.models import ModelUsage


class ModelUsageRead(BaseModel):
    id: int
    task_id: str
    node: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    estimated_cost: str
    created_at: datetime

    @classmethod
    def from_entity(cls, usage: ModelUsage) -> "ModelUsageRead":
        return cls(
            id=usage.id,
            task_id=usage.task_id,
            node=usage.node,
            provider=usage.provider,
            model=usage.model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            latency_ms=usage.latency_ms,
            estimated_cost=usage.estimated_cost,
            created_at=usage.created_at,
        )

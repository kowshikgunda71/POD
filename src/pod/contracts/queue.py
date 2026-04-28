from pydantic import BaseModel
from datetime import datetime
from typing import Literal, Any


class QueueMessage(BaseModel):
    message_id: str
    queue_name: Literal[
        "concept_ingest",
        "design_render",
        "qa_policy",
        "approval_wait",
        "publish",
        "social",
        "analytics",
    ]
    store_id: str | None = None
    correlation_id: str
    payload: dict[str, Any]
    attempt: int = 1
    enqueued_at: datetime
    schema_version: int = 1

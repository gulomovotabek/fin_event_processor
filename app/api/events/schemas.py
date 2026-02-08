import base64
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class EventCreateRequest(BaseModel):
    external_id: str
    source: str
    type: str | None = None
    payload: dict = Field(default_factory=dict)
    max_attempts: int = Field(default=5, ge=1, le=20)


class EventResponse(BaseModel):
    id: uuid.UUID
    external_id: str
    source: str
    type: str | None
    status: str
    attempt_count: int
    max_attempts: int
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None
    next_retry_at: datetime | None

    model_config = {"from_attributes": True}


class ProcessingAttemptResponse(BaseModel):
    id: uuid.UUID
    attempt_number: int
    status: str
    error_type: str | None
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class EventDetailResponse(EventResponse):
    payload: dict
    processing_attempts: list[ProcessingAttemptResponse] = Field(default_factory=list)


class EventListResponse(BaseModel):
    items: list[EventResponse]
    next_cursor: str | None
    has_more: bool


def encode_cursor(created_at: datetime, event_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()},{event_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    raw = base64.urlsafe_b64decode(cursor.encode()).decode()
    ts_str, id_str = raw.split(",", 1)
    return datetime.fromisoformat(ts_str), uuid.UUID(id_str)

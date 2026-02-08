from pydantic import BaseModel, Field


class BulkReprocessRequest(BaseModel):
    source: str | None = None
    max_events: int = Field(default=100, ge=1, le=1000)


class ReprocessResponse(BaseModel):
    id: str | None = None
    status: str
    message: str


class BulkReprocessResponse(BaseModel):
    queued_count: int
    message: str

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.events.schemas import (
    EventCreateRequest,
    EventDetailResponse,
    EventListResponse,
    EventResponse,
    decode_cursor,
    encode_cursor,
)
from app.db.session import get_async_db
from app.dependencies import get_current_user, get_event_service
from app.models.user import User
from app.services.event_service import EventService

router = APIRouter()


@router.post("/", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
async def create_event(
    data: EventCreateRequest,
    response: Response,
    db: AsyncSession = Depends(get_async_db),
    user: User = Depends(get_current_user),
    service: EventService = Depends(get_event_service),
) -> EventResponse:
    event, is_new = await service.ingest_event(
        db,
        external_id=data.external_id,
        source=data.source,
        event_type=data.type,
        payload=data.payload,
        max_attempts=data.max_attempts,
        user=user,
    )
    if not is_new:
        response.status_code = status.HTTP_200_OK
    return EventResponse.model_validate(event)


@router.get("/", response_model=EventListResponse)
async def list_events(
    db: AsyncSession = Depends(get_async_db),
    user: User = Depends(get_current_user),  # noqa: ARG001
    service: EventService = Depends(get_event_service),
    event_status: str | None = Query(None, alias="status"),
    source: str | None = Query(None),
    event_type: str | None = Query(None, alias="type"),
    created_after: datetime | None = Query(None),
    created_before: datetime | None = Query(None),
    cursor: str | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
) -> EventListResponse:
    cursor_created_at = None
    cursor_id = None
    if cursor:
        cursor_created_at, cursor_id = decode_cursor(cursor)

    events = await service.list_events(
        db,
        event_status=event_status,
        source=source,
        event_type=event_type,
        created_after=created_after,
        created_before=created_before,
        cursor_created_at=cursor_created_at,
        cursor_id=cursor_id,
        limit=limit + 1,  # Fetch one extra to determine has_more
    )

    has_more = len(events) > limit
    if has_more:
        events = events[:limit]

    next_cursor = None
    if has_more and events:
        last = events[-1]
        next_cursor = encode_cursor(last.created_at, last.id)

    return EventListResponse(
        items=[EventResponse.model_validate(e) for e in events],
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.get("/{event_id}", response_model=EventDetailResponse)
async def get_event(
    event_id: uuid.UUID,
    db: AsyncSession = Depends(get_async_db),
    user: User = Depends(get_current_user),  # noqa: ARG001
    service: EventService = Depends(get_event_service),
) -> EventDetailResponse:
    event = await service.get_event(db, event_id)
    return EventDetailResponse.model_validate(event)

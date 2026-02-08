import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.schemas import BulkReprocessRequest, BulkReprocessResponse, ReprocessResponse
from app.db.session import get_async_db
from app.dependencies import get_event_service, require_admin
from app.models.user import User
from app.services.event_service import EventService

router = APIRouter()


@router.post(
    "/events/{event_id}/reprocess",
    response_model=ReprocessResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reprocess_event(
    event_id: uuid.UUID,
    db: AsyncSession = Depends(get_async_db),
    admin: User = Depends(require_admin),  # noqa: ARG001
    service: EventService = Depends(get_event_service),
) -> ReprocessResponse:
    event = await service.reprocess_event(db, event_id)
    return ReprocessResponse(
        id=str(event.id),
        status=event.status,
        message="Event queued for reprocessing",
    )


@router.post(
    "/events/reprocess-failed",
    response_model=BulkReprocessResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reprocess_failed_events(
    data: BulkReprocessRequest,
    db: AsyncSession = Depends(get_async_db),
    admin: User = Depends(require_admin),  # noqa: ARG001
    service: EventService = Depends(get_event_service),
) -> BulkReprocessResponse:
    count = await service.bulk_reprocess_failed(db, source=data.source, max_events=data.max_events)
    return BulkReprocessResponse(
        queued_count=count,
        message=f"{count} events queued for reprocessing",
    )

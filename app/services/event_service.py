import uuid
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event
from app.models.user import User
from app.repositories.event_repository import EventRepository
from app.repositories.processing_attempt_repository import ProcessingAttemptRepository
from app.worker.tasks import process_event


class EventService:
    def __init__(
        self,
        event_repo: EventRepository,
        attempt_repo: ProcessingAttemptRepository,
    ) -> None:
        self.event_repo = event_repo
        self.attempt_repo = attempt_repo

    async def ingest_event(
        self,
        db: AsyncSession,
        *,
        external_id: str,
        source: str,
        event_type: str | None,
        payload: dict,
        max_attempts: int,
        user: User,
    ) -> tuple[Event, bool]:
        event, is_new = await self.event_repo.upsert_idempotent(
            db,
            external_id=external_id,
            source=source,
            event_type=event_type,
            payload=payload,
            max_attempts=max_attempts,
            created_by_id=user.id,
        )
        if is_new:
            await db.commit()
            process_event.delay(str(event.id))
        return event, is_new

    async def get_event(self, db: AsyncSession, event_id: uuid.UUID) -> Event:
        event = await self.event_repo.get_by_id_with_attempts(db, event_id)
        if not event:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event not found",
            )
        return event

    async def list_events(
        self,
        db: AsyncSession,
        *,
        event_status: str | None = None,
        source: str | None = None,
        event_type: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        cursor_created_at: datetime | None = None,
        cursor_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[Event]:
        return await self.event_repo.list_filtered(
            db,
            status=event_status,
            source=source,
            event_type=event_type,
            created_after=created_after,
            created_before=created_before,
            cursor_created_at=cursor_created_at,
            cursor_id=cursor_id,
            limit=limit,
        )

    async def reprocess_event(self, db: AsyncSession, event_id: uuid.UUID) -> Event:
        event = await self.event_repo.get_by_id(db, event_id)
        if not event:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event not found",
            )
        if event.status != "failed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Event is not in failed state",
            )
        event = await self.event_repo.reprocess_single(db, event)
        await db.commit()
        process_event.delay(str(event.id))
        return event

    async def bulk_reprocess_failed(
        self,
        db: AsyncSession,
        *,
        source: str | None = None,
        max_events: int = 100,
    ) -> int:
        events = await self.event_repo.bulk_reprocess_failed(
            db, source=source, max_events=max_events
        )
        await db.commit()
        for event in events:
            process_event.delay(str(event.id))
        return len(events)

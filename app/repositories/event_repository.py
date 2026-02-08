import json
import uuid
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, selectinload

from app.models.event import Event


class EventRepository:
    async def get_by_id(self, db: AsyncSession, event_id: uuid.UUID) -> Event | None:
        return await db.get(Event, event_id)

    async def get_by_id_with_attempts(self, db: AsyncSession, event_id: uuid.UUID) -> Event | None:
        result = await db.execute(
            select(Event)
            .options(selectinload(Event.processing_attempts))
            .where(Event.id == event_id)
        )
        return result.scalar_one_or_none()

    async def upsert_idempotent(
        self,
        db: AsyncSession,
        *,
        external_id: str,
        source: str,
        event_type: str | None,
        payload: dict,
        max_attempts: int,
        created_by_id: uuid.UUID,
    ) -> tuple[Event, bool]:
        """Insert or return existing event. Returns (event, is_new)."""
        # Try insert with ON CONFLICT DO NOTHING
        stmt = text(
            "INSERT INTO events"
            " (external_id, source, type, payload, max_attempts, created_by_id)"
            " VALUES (:external_id, :source, :type,"
            " CAST(:payload AS jsonb), :max_attempts, :created_by_id)"
            " ON CONFLICT (external_id, source) DO NOTHING"
            " RETURNING id"
        )

        result = await db.execute(
            stmt,
            {
                "external_id": external_id,
                "source": source,
                "type": event_type,
                "payload": json.dumps(payload),
                "max_attempts": max_attempts,
                "created_by_id": created_by_id,
            },
        )
        row = result.fetchone()

        if row is not None:
            # New row inserted — fetch the full ORM object
            event = await self.get_by_id(db, row[0])
            assert event is not None
            return event, True

        # Conflict — fetch existing
        existing = await db.execute(
            select(Event).where(
                Event.external_id == external_id,
                Event.source == source,
            )
        )
        event = existing.scalar_one()
        return event, False

    async def list_filtered(
        self,
        db: AsyncSession,
        *,
        status: str | None = None,
        source: str | None = None,
        event_type: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        cursor_created_at: datetime | None = None,
        cursor_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[Event]:
        """Cursor-paginated filtered listing, ordered by created_at DESC, id DESC."""
        query = select(Event)

        if status:
            query = query.where(Event.status == status)
        if source:
            query = query.where(Event.source == source)
        if event_type:
            query = query.where(Event.type == event_type)
        if created_after:
            query = query.where(Event.created_at >= created_after)
        if created_before:
            query = query.where(Event.created_at <= created_before)

        # Cursor-based pagination: fetch rows older than cursor
        if cursor_created_at is not None and cursor_id is not None:
            query = query.where(
                (Event.created_at < cursor_created_at)
                | ((Event.created_at == cursor_created_at) & (Event.id < cursor_id))
            )

        query = query.order_by(Event.created_at.desc(), Event.id.desc()).limit(limit)

        result = await db.execute(query)
        return list(result.scalars().all())

    async def reprocess_single(self, db: AsyncSession, event: Event) -> Event:
        """Reset a failed event to pending for reprocessing."""
        event.status = "pending"
        event.next_retry_at = func.now()
        await db.flush()
        return event

    async def bulk_reprocess_failed(
        self,
        db: AsyncSession,
        *,
        source: str | None = None,
        max_events: int = 100,
    ) -> list[Event]:
        """Reset failed events to pending. Returns events that were reset."""
        query = (
            select(Event)
            .where(
                Event.status == "failed",
                Event.attempt_count < Event.max_attempts,
            )
            .limit(max_events)
        )
        if source:
            query = query.where(Event.source == source)

        result = await db.execute(query)
        events = list(result.scalars().all())

        for event in events:
            event.status = "pending"
            event.next_retry_at = func.now()

        await db.flush()
        return events

    # --- Sync methods for Celery workers ---

    def acquire_for_processing_sync(self, db: Session, event_id: uuid.UUID) -> Event | None:
        """SELECT FOR UPDATE SKIP LOCKED — sync version for Celery."""
        result = db.execute(
            select(Event)
            .where(Event.id == event_id, Event.status == "pending")
            .with_for_update(skip_locked=True)
        )
        event = result.scalar_one_or_none()
        if event is None:
            return None

        event.status = "processing"
        event.attempt_count += 1
        db.flush()
        return event

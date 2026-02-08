import traceback
from datetime import datetime, timedelta, timezone

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import func, select

from app.core.exceptions import FatalError, RetryableError
from app.db.session import SyncSessionLocal
from app.models.event import Event
from app.repositories.event_repository import EventRepository
from app.repositories.processing_attempt_repository import ProcessingAttemptRepository
from app.services.processing_service import calculate_next_retry, execute_processing
from app.worker.celery_app import celery_app

logger = structlog.get_logger()

event_repo = EventRepository()
attempt_repo = ProcessingAttemptRepository()


@celery_app.task(
    name="process_event",
    bind=True,
    max_retries=None,
    acks_late=True,
    reject_on_worker_lost=True,
    time_limit=300,
    soft_time_limit=270,
)
def process_event(self, event_id: str) -> dict:
    """Process a single event through the state machine."""
    log = logger.bind(event_id=event_id, celery_task_id=self.request.id)
    log.info("task.started")

    db = SyncSessionLocal()
    attempt = None
    try:
        # 1. Acquire the event with SELECT FOR UPDATE SKIP LOCKED
        event = event_repo.acquire_for_processing_sync(db, event_id)
        if event is None:
            log.warning("task.skipped", reason="event not acquirable or not pending")
            db.commit()
            return {"status": "skipped", "event_id": event_id}

        # 2. Create ProcessingAttempt record
        attempt = attempt_repo.create_sync(
            db, event_id=event.id, attempt_number=event.attempt_count
        )
        db.commit()

        # 3. Execute processing logic
        execute_processing(event)

        # 4. Mark success
        event.status = "processed"
        event.processed_at = datetime.now(timezone.utc)
        attempt_repo.mark_success(db, attempt)
        db.commit()

        log.info("task.completed", attempt=event.attempt_count)
        return {"status": "processed", "event_id": event_id}

    except RetryableError as exc:
        db.rollback()
        return _handle_retryable(db, event_id, attempt, exc, log)

    except FatalError as exc:
        db.rollback()
        return _handle_fatal(db, event_id, attempt, exc, log)

    except SoftTimeLimitExceeded:
        db.rollback()
        return _handle_retryable(
            db, event_id, attempt, TimeoutError("Soft time limit exceeded"), log
        )

    except Exception as exc:
        db.rollback()
        # Unknown errors treated as retryable (fail open), bounded by max_attempts
        return _handle_retryable(db, event_id, attempt, exc, log)

    finally:
        db.close()


def _handle_retryable(db, event_id: str, attempt, exc: Exception, log) -> dict:
    """Handle a retryable failure: schedule retry or mark failed if exhausted."""
    log.warning(
        "task.retryable_failure",
        error_type=type(exc).__name__,
        error_message=str(exc),
    )
    try:
        event = db.get(Event, event_id)
        if event is None:
            log.error("task.event_not_found_during_retry")
            return {"status": "error", "event_id": event_id}

        if attempt:
            attempt_repo.mark_failed(
                db,
                attempt,
                error_type=type(exc).__name__,
                error_message=str(exc),
                error_stack=traceback.format_exc(),
            )

        if event.attempt_count >= event.max_attempts:
            event.status = "failed"
            log.error("task.max_attempts_exhausted", attempts=event.attempt_count)
            db.commit()
            return {"status": "failed", "event_id": event_id}

        # Schedule retry via DB state (picked up by Celery Beat)
        event.status = "pending"
        event.next_retry_at = calculate_next_retry(event.attempt_count)
        db.commit()

        log.info(
            "task.retry_scheduled",
            next_retry_at=event.next_retry_at.isoformat(),
            attempt=event.attempt_count,
        )
        return {"status": "retry_scheduled", "event_id": event_id}

    except Exception as inner_exc:
        log.error(
            "task.retry_handling_failed",
            error=str(inner_exc),
            original_error=str(exc),
        )
        db.rollback()
        return {"status": "error", "event_id": event_id}


def _handle_fatal(db, event_id: str, attempt, exc: Exception, log) -> dict:
    """Handle a fatal failure: mark event as permanently failed."""
    log.error(
        "task.fatal_failure",
        error_type=type(exc).__name__,
        error_message=str(exc),
    )
    try:
        event = db.get(Event, event_id)
        if event is None:
            log.error("task.event_not_found_during_fatal")
            return {"status": "error", "event_id": event_id}

        event.status = "failed"

        if attempt:
            attempt_repo.mark_failed(
                db,
                attempt,
                error_type=type(exc).__name__,
                error_message=str(exc),
                error_stack=traceback.format_exc(),
            )

        db.commit()
        return {"status": "failed", "event_id": event_id}

    except Exception as inner_exc:
        log.error(
            "task.fatal_handling_failed",
            error=str(inner_exc),
            original_error=str(exc),
        )
        db.rollback()
        return {"status": "error", "event_id": event_id}


@celery_app.task(name="retry_due_events")
def retry_due_events() -> dict:
    """Query events due for retry and dispatch them to workers."""
    db = SyncSessionLocal()
    try:
        result = db.execute(
            select(Event.id)
            .where(
                Event.status == "pending",
                Event.next_retry_at.isnot(None),
                Event.next_retry_at <= func.now(),
            )
            .limit(100)
        )
        event_ids = list(result.scalars().all())

        for eid in event_ids:
            process_event.delay(str(eid))

        logger.info("retry_due_events.completed", count=len(event_ids))
        return {"dispatched": len(event_ids)}

    finally:
        db.close()


@celery_app.task(name="detect_stuck_events")
def detect_stuck_events() -> dict:
    """Recover events stuck in 'processing' due to worker crashes."""
    stuck_threshold = datetime.now(timezone.utc) - timedelta(minutes=10)
    db = SyncSessionLocal()
    try:
        result = db.execute(
            select(Event)
            .where(
                Event.status == "processing",
                Event.updated_at < stuck_threshold,
            )
            .with_for_update(skip_locked=True)
        )
        stuck_events = list(result.scalars().all())

        for event in stuck_events:
            if event.attempt_count < event.max_attempts:
                event.status = "pending"
                event.next_retry_at = datetime.now(timezone.utc)
            else:
                event.status = "failed"

        db.commit()
        logger.info("detect_stuck_events.completed", count=len(stuck_events))
        return {"recovered": len(stuck_events)}

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

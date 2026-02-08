import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.processing_attempt import ProcessingAttempt


class ProcessingAttemptRepository:
    def create_sync(
        self,
        db: Session,
        *,
        event_id: uuid.UUID,
        attempt_number: int,
    ) -> ProcessingAttempt:
        attempt = ProcessingAttempt(
            event_id=event_id,
            attempt_number=attempt_number,
            status="failed",  # Default to failed; updated to success on completion
            started_at=datetime.now(timezone.utc),
        )
        db.add(attempt)
        db.flush()
        return attempt

    def mark_success(self, db: Session, attempt: ProcessingAttempt) -> None:
        attempt.status = "success"
        attempt.finished_at = datetime.now(timezone.utc)
        db.flush()

    def mark_failed(
        self,
        db: Session,
        attempt: ProcessingAttempt,
        *,
        error_type: str,
        error_message: str,
        error_stack: str | None = None,
    ) -> None:
        attempt.status = "failed"
        attempt.error_type = error_type
        attempt.error_message = error_message
        attempt.error_stack = error_stack
        attempt.finished_at = datetime.now(timezone.utc)
        db.flush()

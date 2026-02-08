"""Worker task tests using a real PostgreSQL database with monkeypatched processing logic."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import FatalError, RetryableError
from app.models import Base
from app.models.event import Event
from app.models.processing_attempt import ProcessingAttempt
from app.models.user import User

TEST_SYNC_DB_URL = "postgresql+psycopg2://postgres:postgres@localhost:5433/eventprocessor"

_sync_engine = create_engine(TEST_SYNC_DB_URL, echo=False)
_SyncTestSession = sessionmaker(bind=_sync_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _setup_tables():
    """Ensure tables exist and are clean for each test."""
    Base.metadata.create_all(_sync_engine)
    yield
    with _sync_engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE processing_attempts, events, users CASCADE"))


@pytest.fixture
def db() -> Session:
    session = _SyncTestSession()
    yield session
    session.close()


@pytest.fixture
def test_user(db: Session) -> User:
    from app.core.security import hash_password

    user = User(
        id=uuid.uuid4(),
        email="worker-test@example.com",
        password_hash=hash_password("TestPass123!"),
        role="user",
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def pending_event(db: Session, test_user: User) -> Event:
    event = Event(
        id=uuid.uuid4(),
        external_id=f"worker-test-{uuid.uuid4().hex[:8]}",
        source="test-source",
        type="test.event",
        payload={"key": "value"},
        status="pending",
        attempt_count=0,
        max_attempts=3,
        created_by_id=test_user.id,
    )
    db.add(event)
    db.commit()
    return event


def _call_process_event(event_id: str) -> dict:
    """Call process_event task synchronously with a mocked request context."""
    from app.worker.tasks import process_event

    # Push a fake request context for the bound task
    process_event.push_request(id="test-celery-id")
    try:
        return process_event.run(event_id)
    finally:
        process_event.pop_request()


class TestProcessEvent:
    """Tests for the process_event Celery task."""

    @patch("app.worker.tasks.execute_processing")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_success(
        self, mock_session_cls, mock_execute, db: Session, pending_event: Event
    ):
        event_id = pending_event.id
        mock_session_cls.return_value = db
        mock_execute.return_value = None

        result = _call_process_event(str(event_id))

        assert result["status"] == "processed"
        assert result["event_id"] == str(event_id)

        event = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert event.status == "processed"
        assert event.processed_at is not None
        assert event.attempt_count == 1

        attempts = (
            db.execute(select(ProcessingAttempt).where(ProcessingAttempt.event_id == event_id))
            .scalars()
            .all()
        )
        assert len(attempts) == 1
        assert attempts[0].status == "success"

    @patch("app.worker.tasks.execute_processing")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_retryable_error_schedules_retry(
        self, mock_session_cls, mock_execute, db: Session, pending_event: Event
    ):
        event_id = pending_event.id
        mock_session_cls.return_value = db
        mock_execute.side_effect = RetryableError("Connection timeout")

        result = _call_process_event(str(event_id))

        assert result["status"] == "retry_scheduled"

        event = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert event.status == "pending"
        assert event.next_retry_at is not None
        assert event.attempt_count == 1

    @patch("app.worker.tasks.execute_processing")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_retryable_error_max_attempts_marks_failed(
        self, mock_session_cls, mock_execute, db: Session, pending_event: Event
    ):
        event_id = pending_event.id
        pending_event.attempt_count = 2
        db.commit()

        mock_session_cls.return_value = db
        mock_execute.side_effect = RetryableError("Still failing")

        result = _call_process_event(str(event_id))

        assert result["status"] == "failed"

        event = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert event.status == "failed"

    @patch("app.worker.tasks.execute_processing")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_fatal_error_marks_failed(
        self, mock_session_cls, mock_execute, db: Session, pending_event: Event
    ):
        event_id = pending_event.id
        mock_session_cls.return_value = db
        mock_execute.side_effect = FatalError("Invalid payload")

        result = _call_process_event(str(event_id))

        assert result["status"] == "failed"

        event = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert event.status == "failed"

        attempts = (
            db.execute(select(ProcessingAttempt).where(ProcessingAttempt.event_id == event_id))
            .scalars()
            .all()
        )
        assert len(attempts) == 1
        assert attempts[0].status == "failed"
        assert attempts[0].error_type == "FatalError"
        assert "Invalid payload" in attempts[0].error_message

    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_skips_non_pending(
        self, mock_session_cls, db: Session, pending_event: Event
    ):
        pending_event.status = "processed"
        db.commit()

        mock_session_cls.return_value = db

        result = _call_process_event(str(pending_event.id))

        assert result["status"] == "skipped"

    @patch("app.worker.tasks.execute_processing")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_process_event_unknown_exception_treated_as_retryable(
        self, mock_session_cls, mock_execute, db: Session, pending_event: Event
    ):
        event_id = pending_event.id
        mock_session_cls.return_value = db
        mock_execute.side_effect = RuntimeError("Unexpected error")

        result = _call_process_event(str(event_id))

        assert result["status"] == "retry_scheduled"

        event = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert event.status == "pending"
        assert event.next_retry_at is not None


class TestRetryDueEvents:
    """Tests for the retry_due_events periodic task."""

    @patch("app.worker.tasks.process_event.delay")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_dispatches_due_events(
        self, mock_session_cls, mock_delay, db: Session, test_user: User
    ):
        mock_session_cls.return_value = db

        for i in range(3):
            event = Event(
                id=uuid.uuid4(),
                external_id=f"retry-due-{i}",
                source="test",
                payload={},
                status="pending",
                next_retry_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                created_by_id=test_user.id,
            )
            db.add(event)
        db.commit()

        from app.worker.tasks import retry_due_events

        result = retry_due_events()

        assert result["dispatched"] == 3
        assert mock_delay.call_count == 3

    @patch("app.worker.tasks.process_event.delay")
    @patch("app.worker.tasks.SyncSessionLocal")
    def test_skips_events_not_yet_due(
        self, mock_session_cls, mock_delay, db: Session, test_user: User
    ):
        mock_session_cls.return_value = db

        event = Event(
            id=uuid.uuid4(),
            external_id="not-yet-due",
            source="test",
            payload={},
            status="pending",
            next_retry_at=datetime.now(timezone.utc) + timedelta(hours=1),
            created_by_id=test_user.id,
        )
        db.add(event)
        db.commit()

        from app.worker.tasks import retry_due_events

        result = retry_due_events()

        assert result["dispatched"] == 0
        mock_delay.assert_not_called()


class TestDetectStuckEvents:
    """Tests for the detect_stuck_events periodic task."""

    @patch("app.worker.tasks.SyncSessionLocal")
    def test_recovers_stuck_processing_event(self, mock_session_cls, db: Session, test_user: User):
        mock_session_cls.return_value = db

        event = Event(
            id=uuid.uuid4(),
            external_id="stuck-event",
            source="test",
            payload={},
            status="processing",
            attempt_count=1,
            max_attempts=5,
            created_by_id=test_user.id,
        )
        db.add(event)
        db.commit()
        event_id = event.id

        # Simulate stuck by setting updated_at to >10 min ago
        db.execute(
            text("UPDATE events SET updated_at = :ts WHERE id = :id"),
            {"ts": datetime.now(timezone.utc) - timedelta(minutes=15), "id": event_id},
        )
        db.commit()

        from app.worker.tasks import detect_stuck_events

        result = detect_stuck_events()

        assert result["recovered"] == 1

        # Re-query to check status (task closes its session, detaching objects)
        refreshed = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert refreshed.status == "pending"

    @patch("app.worker.tasks.SyncSessionLocal")
    def test_marks_stuck_event_failed_when_max_attempts(
        self, mock_session_cls, db: Session, test_user: User
    ):
        mock_session_cls.return_value = db

        event = Event(
            id=uuid.uuid4(),
            external_id="stuck-exhausted",
            source="test",
            payload={},
            status="processing",
            attempt_count=5,
            max_attempts=5,
            created_by_id=test_user.id,
        )
        db.add(event)
        db.commit()
        event_id = event.id

        db.execute(
            text("UPDATE events SET updated_at = :ts WHERE id = :id"),
            {"ts": datetime.now(timezone.utc) - timedelta(minutes=15), "id": event_id},
        )
        db.commit()

        from app.worker.tasks import detect_stuck_events

        result = detect_stuck_events()

        assert result["recovered"] == 1

        refreshed = db.execute(select(Event).where(Event.id == event_id)).scalar_one()
        assert refreshed.status == "failed"

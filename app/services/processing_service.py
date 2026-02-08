import random
from datetime import datetime, timedelta, timezone

import structlog

from app.core.exceptions import FatalError, RetryableError
from app.models.event import Event

logger = structlog.get_logger()

BASE_DELAY = 2.0
MAX_DELAY = 3600.0  # 1 hour cap


def calculate_next_retry(attempt_count: int) -> datetime:
    """Exponential backoff with full jitter.

    delay = random(0, min(max_delay, base * 2^attempt))
    """
    exp_delay = min(MAX_DELAY, BASE_DELAY * (2**attempt_count))
    jittered_delay = random.uniform(0, exp_delay)
    return datetime.now(timezone.utc) + timedelta(seconds=jittered_delay)


def execute_processing(event: Event) -> dict:
    """Process an event's payload.

    This is the extensibility point. In a real system, this would dispatch
    to type-specific handlers, call downstream APIs, etc.

    Raises:
        RetryableError: For transient failures.
        FatalError: For permanent failures.
    """
    log = logger.bind(event_id=str(event.id), event_type=event.type, source=event.source)
    log.info("processing.execute", payload_keys=list(event.payload.keys()))

    # Simulate type-based processing dispatch
    # In production, replace with real processing logic
    event_type = event.type or "default"

    if event_type == "test.fatal":
        raise FatalError("Simulated fatal error for testing")
    if event_type == "test.retryable":
        raise RetryableError("Simulated retryable error for testing")

    # Default: successful processing
    return {"processed": True, "event_type": event_type}

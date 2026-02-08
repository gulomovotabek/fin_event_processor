from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import FatalError, RetryableError
from app.services.processing_service import calculate_next_retry, execute_processing


def test_calculate_next_retry_returns_future_datetime():
    result = calculate_next_retry(1)
    assert isinstance(result, datetime)
    assert result > datetime.now(timezone.utc)


def test_calculate_next_retry_increases_with_attempts():
    """Higher attempt counts should produce larger maximum delays (on average)."""
    # Run multiple samples to get average
    samples = 100
    avg_delay_low = (
        sum(
            (calculate_next_retry(1) - datetime.now(timezone.utc)).total_seconds()
            for _ in range(samples)
        )
        / samples
    )
    avg_delay_high = (
        sum(
            (calculate_next_retry(5) - datetime.now(timezone.utc)).total_seconds()
            for _ in range(samples)
        )
        / samples
    )
    # With full jitter, average of uniform(0, max) = max/2
    # attempt 1: avg ~2, attempt 5: avg ~32
    assert avg_delay_high > avg_delay_low


def test_calculate_next_retry_capped_at_max():
    """Even very high attempt counts should not exceed max delay."""
    result = calculate_next_retry(100)
    max_possible = datetime.now(timezone.utc) + timedelta(hours=1, seconds=5)
    assert result < max_possible


def test_execute_processing_success():
    event = MagicMock()
    event.id = "test-id"
    event.type = "payment.completed"
    event.source = "test"
    event.payload = {"amount": 100}

    result = execute_processing(event)
    assert result["processed"] is True


def test_execute_processing_fatal_error():
    event = MagicMock()
    event.id = "test-id"
    event.type = "test.fatal"
    event.source = "test"
    event.payload = {}

    with pytest.raises(FatalError):
        execute_processing(event)


def test_execute_processing_retryable_error():
    event = MagicMock()
    event.id = "test-id"
    event.type = "test.retryable"
    event.source = "test"
    event.payload = {}

    with pytest.raises(RetryableError):
        execute_processing(event)

from app.core.exceptions import EventProcessingError, FatalError, RetryableError


def test_exception_hierarchy():
    assert issubclass(RetryableError, EventProcessingError)
    assert issubclass(FatalError, EventProcessingError)
    assert issubclass(EventProcessingError, Exception)


def test_retryable_error():
    exc = RetryableError("Connection timeout")
    assert str(exc) == "Connection timeout"
    assert isinstance(exc, EventProcessingError)


def test_fatal_error():
    exc = FatalError("Invalid payload")
    assert str(exc) == "Invalid payload"
    assert isinstance(exc, EventProcessingError)

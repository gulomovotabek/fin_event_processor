class EventProcessingError(Exception):
    """Base for all event processing errors."""


class RetryableError(EventProcessingError):
    """Transient failure — retry makes sense.

    Examples: network timeout, 503 from downstream, temporary DB lock.
    """


class FatalError(EventProcessingError):
    """Permanent failure — retrying will produce the same result.

    Examples: malformed payload, business rule violation, 400 from downstream.
    """

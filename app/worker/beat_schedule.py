CELERY_BEAT_SCHEDULE = {
    "retry-due-events": {
        "task": "retry_due_events",
        "schedule": 30.0,
    },
    "detect-stuck-events": {
        "task": "detect_stuck_events",
        "schedule": 300.0,
    },
}

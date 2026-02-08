from celery import Celery

from app.config import settings
from app.worker.beat_schedule import CELERY_BEAT_SCHEDULE

celery_app = Celery(
    "event_processor",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    result_expires=3600,
    worker_max_tasks_per_child=200,
    beat_schedule=CELERY_BEAT_SCHEDULE,
)

# Auto-discover tasks in app.worker.tasks
celery_app.autodiscover_tasks(["app.worker"])

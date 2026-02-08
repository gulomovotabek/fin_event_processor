import time
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.config import settings
from app.db.session import AsyncSessionLocal

router = APIRouter()
logger = structlog.get_logger()


async def _check_database() -> dict:
    try:
        start = time.perf_counter()
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {"status": "healthy", "latency_ms": latency_ms}
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


async def _check_redis() -> dict:
    try:
        import redis.asyncio as aioredis

        start = time.perf_counter()
        r = aioredis.from_url(settings.redis_url)
        await r.ping()
        await r.aclose()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {"status": "healthy", "latency_ms": latency_ms}
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


async def _check_celery() -> dict:
    try:
        from app.worker.celery_app import celery_app

        inspector = celery_app.control.inspect(timeout=2.0)
        active_workers = inspector.ping()
        if active_workers:
            return {"status": "healthy", "active_workers": len(active_workers)}
        return {"status": "unhealthy", "error": "No active workers"}
    except Exception as exc:
        return {"status": "unhealthy", "error": str(exc)}


@router.get("/health")
async def health_check(response: Response) -> dict:
    db_check = await _check_database()
    redis_check = await _check_redis()
    celery_check = await _check_celery()

    checks = {
        "database": db_check,
        "redis": redis_check,
        "celery": celery_check,
    }

    all_healthy = all(c["status"] == "healthy" for c in checks.values())
    overall_status = "healthy" if all_healthy else "degraded"

    if not all_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": overall_status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
    }

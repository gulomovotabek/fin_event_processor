import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    """Health check should return even if Redis/Celery aren't fully available in test."""
    response = await client.get("/api/v1/health")
    # Accept either 200 (all healthy) or 503 (degraded) since Redis/Celery may not be up
    assert response.status_code in (200, 503)
    data = response.json()
    assert "status" in data
    assert "checks" in data
    assert "database" in data["checks"]
    assert "redis" in data["checks"]
    assert "celery" in data["checks"]
    assert "timestamp" in data

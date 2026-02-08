from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.event import Event


@pytest.mark.asyncio
async def test_admin_reprocess_requires_admin(client: AsyncClient, auth_headers: dict):
    """Regular user cannot access admin endpoints."""
    fake_id = "00000000-0000-0000-0000-000000000000"
    response = await client.post(
        f"/api/v1/admin/events/{fake_id}/reprocess",
        headers=auth_headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Admin access required"


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_admin_reprocess_failed_event(
    mock_delay, client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    # Create a failed event directly
    event = Event(
        external_id="fail-reprocess-1",
        source="test",
        payload={},
        status="failed",
        attempt_count=3,
        max_attempts=5,
        created_by_id=(await _get_admin_id(client, admin_headers)),
    )
    db_session.add(event)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/admin/events/{event.id}/reprocess",
        headers=admin_headers,
    )
    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "pending"
    assert "queued for reprocessing" in data["message"]


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_admin_reprocess_non_failed_event_returns_409(
    mock_delay, client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    event = Event(
        external_id="pending-reprocess",
        source="test",
        payload={},
        status="pending",
        created_by_id=(await _get_admin_id(client, admin_headers)),
    )
    db_session.add(event)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/admin/events/{event.id}/reprocess",
        headers=admin_headers,
    )
    assert response.status_code == 409


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_admin_bulk_reprocess(
    mock_delay, client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    admin_id = await _get_admin_id(client, admin_headers)
    for i in range(3):
        event = Event(
            external_id=f"bulk-fail-{i}",
            source="bulk-source",
            payload={},
            status="failed",
            attempt_count=1,
            max_attempts=5,
            created_by_id=admin_id,
        )
        db_session.add(event)
    await db_session.commit()

    response = await client.post(
        "/api/v1/admin/events/reprocess-failed",
        json={"source": "bulk-source", "max_events": 10},
        headers=admin_headers,
    )
    assert response.status_code == 202
    data = response.json()
    assert data["queued_count"] == 3


async def _get_admin_id(client: AsyncClient, admin_headers: dict):
    """Helper to extract admin user ID from a protected endpoint."""
    # We use the token to decode the user ID
    from app.core.security import decode_access_token

    token = admin_headers["Authorization"].split(" ")[1]
    payload = decode_access_token(token)
    import uuid

    return uuid.UUID(payload["sub"])

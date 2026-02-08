from unittest.mock import patch

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_create_event_success(mock_delay, client: AsyncClient, auth_headers: dict):
    response = await client.post(
        "/api/v1/events/",
        json={
            "external_id": "txn-001",
            "source": "payment-gateway",
            "type": "payment.completed",
            "payload": {"amount": 99.99, "currency": "USD"},
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["external_id"] == "txn-001"
    assert data["source"] == "payment-gateway"
    assert data["status"] == "pending"
    assert data["attempt_count"] == 0
    mock_delay.assert_called_once()


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_create_event_idempotent(mock_delay, client: AsyncClient, auth_headers: dict):
    payload = {
        "external_id": "txn-dup-001",
        "source": "payment-gateway",
        "payload": {"amount": 50.0},
    }
    resp1 = await client.post("/api/v1/events/", json=payload, headers=auth_headers)
    assert resp1.status_code == 201

    resp2 = await client.post("/api/v1/events/", json=payload, headers=auth_headers)
    assert resp2.status_code == 200

    # Same event returned
    assert resp1.json()["id"] == resp2.json()["id"]
    # Only dispatched once
    assert mock_delay.call_count == 1


@pytest.mark.asyncio
async def test_create_event_unauthenticated(client: AsyncClient):
    response = await client.post(
        "/api/v1/events/",
        json={"external_id": "x", "source": "y", "payload": {}},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_list_events(mock_delay, client: AsyncClient, auth_headers: dict):
    # Create a few events
    for i in range(3):
        await client.post(
            "/api/v1/events/",
            json={
                "external_id": f"list-test-{i}",
                "source": "test-source",
                "payload": {},
            },
            headers=auth_headers,
        )

    response = await client.get("/api/v1/events/", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) >= 3
    assert "next_cursor" in data
    assert "has_more" in data


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_list_events_with_status_filter(mock_delay, client: AsyncClient, auth_headers: dict):
    await client.post(
        "/api/v1/events/",
        json={"external_id": "filter-test-1", "source": "test-source", "payload": {}},
        headers=auth_headers,
    )

    response = await client.get(
        "/api/v1/events/", params={"status": "pending"}, headers=auth_headers
    )
    assert response.status_code == 200
    for item in response.json()["items"]:
        assert item["status"] == "pending"


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_list_events_pagination(mock_delay, client: AsyncClient, auth_headers: dict):
    for i in range(5):
        await client.post(
            "/api/v1/events/",
            json={
                "external_id": f"page-test-{i}",
                "source": "page-source",
                "payload": {},
            },
            headers=auth_headers,
        )

    # First page
    resp1 = await client.get(
        "/api/v1/events/",
        params={"limit": 2, "source": "page-source"},
        headers=auth_headers,
    )
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert len(data1["items"]) == 2
    assert data1["has_more"] is True
    assert data1["next_cursor"] is not None

    # Second page
    resp2 = await client.get(
        "/api/v1/events/",
        params={"limit": 2, "source": "page-source", "cursor": data1["next_cursor"]},
        headers=auth_headers,
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert len(data2["items"]) == 2

    # No overlap between pages
    ids1 = {item["id"] for item in data1["items"]}
    ids2 = {item["id"] for item in data2["items"]}
    assert ids1.isdisjoint(ids2)


@pytest.mark.asyncio
@patch("app.services.event_service.process_event.delay")
async def test_get_event_detail(mock_delay, client: AsyncClient, auth_headers: dict):
    create_resp = await client.post(
        "/api/v1/events/",
        json={
            "external_id": "detail-test",
            "source": "test-source",
            "type": "test.event",
            "payload": {"key": "value"},
        },
        headers=auth_headers,
    )
    event_id = create_resp.json()["id"]

    response = await client.get(f"/api/v1/events/{event_id}", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == event_id
    assert data["payload"] == {"key": "value"}
    assert "processing_attempts" in data


@pytest.mark.asyncio
async def test_get_event_not_found(client: AsyncClient, auth_headers: dict):
    fake_id = "00000000-0000-0000-0000-000000000000"
    response = await client.get(f"/api/v1/events/{fake_id}", headers=auth_headers)
    assert response.status_code == 404

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from rework.webhooks import sign_webhook_payload


@pytest.mark.asyncio
async def test_webhook_hmac_signing_and_delivery_log(env):
    c = env["client"]
    wh_dispatcher = env["webhooks"]

    created = c.post(
        "/api/webhooks",
        json={"name": "Wake hook", "url": "https://hook.example.test/rework", "events": ["gate.resolved", "webhook.test"]},
    ).json()
    secret = created["secret"]
    assert secret.startswith("whsec_")

    received: list[tuple[dict[str, str], bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append((dict(request.headers), request.content))
        return httpx.Response(200, json={"received": True})

    wh_dispatcher._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    deliveries = await wh_dispatcher.dispatch_now("gate.resolved", {"gate_id": "g1", "decision": "Ship"})
    assert len(deliveries) == 1
    assert deliveries[0].ok is True
    assert deliveries[0].status_code == 200
    assert len(received) == 1

    headers, body = received[0]
    assert headers["x-rework-event"] == "gate.resolved"
    assert headers["x-rework-signature-256"] == sign_webhook_payload(secret, body)
    parsed = json.loads(body)
    assert parsed["data"]["gate_id"] == "g1"

    log = c.get(f"/api/webhooks/{created['id']}/deliveries").json()
    assert len(log) == 1
    assert log[0]["ok"] is True


@pytest.mark.asyncio
async def test_sse_broker_publishes_events(env):
    broker = env["broker"]
    gen = broker.subscribe(keepalive_seconds=1.0)
    first = await anext(gen)
    assert "event: connected" in first

    broker.publish("issue.changed", {"key": "OPS-1"})
    second = await anext(gen)
    assert "event: issue.changed" in second
    assert "OPS-1" in second
    await gen.aclose()

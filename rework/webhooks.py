from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
from typing import Any

import httpx
from sqlalchemy.orm import Session, sessionmaker

from rework.config import settings
from rework.models import Webhook, WebhookDelivery, new_id, utcnow

logger = logging.getLogger("rework.webhooks")


def sign_webhook_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def generate_webhook_secret() -> str:
    return f"whsec_{secrets.token_urlsafe(32)}"


def _matches_event(subscribed: list[str], event_type: str) -> bool:
    if "*" in subscribed or event_type in subscribed:
        return True
    prefix = event_type.split(".", 1)[0] + ".*"
    return prefix in subscribed


class WebhookDispatcher:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._tasks: set[asyncio.Task[None]] = set()
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=settings.webhook_timeout_seconds)
        return self._client

    async def close(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    def dispatch_background(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        agent_id: str | None = None,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.dispatch_now(event_type, payload, agent_id=agent_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def dispatch_now(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        agent_id: str | None = None,
    ) -> list[WebhookDelivery]:
        with self._session_factory() as db:
            hooks = db.query(Webhook).filter(Webhook.enabled.is_(True)).all()
            targets = [
                {
                    "id": h.id,
                    "url": h.url,
                    "secret": h.secret,
                    "agent_id": h.agent_id,
                    "events": json.loads(h.events_json or '["*"]'),
                }
                for h in hooks
                if (h.agent_id is None or h.agent_id == agent_id)
                and _matches_event(json.loads(h.events_json or '["*"]'), event_type)
            ]

        deliveries: list[WebhookDelivery] = []
        for target in targets:
            delivery = await self._deliver_one(target, event_type, payload)
            deliveries.append(delivery)
        return deliveries

    async def send_test(self, webhook: Webhook) -> WebhookDelivery:
        target = {
            "id": webhook.id,
            "url": webhook.url,
            "secret": webhook.secret,
        }
        return await self._deliver_one(
            target,
            "webhook.test",
            {"message": "Test delivery from reWORK", "webhook_id": webhook.id},
            max_attempts=1,
        )

    async def _deliver_one(
        self,
        target: dict[str, Any],
        event_type: str,
        payload: dict[str, Any],
        *,
        max_attempts: int | None = None,
    ) -> WebhookDelivery:
        attempts_limit = max_attempts or max(1, settings.webhook_max_attempts)
        envelope = {
            "event": event_type,
            "timestamp": utcnow().isoformat(),
            "data": payload,
        }
        body = json.dumps(envelope, default=str, separators=(",", ":")).encode("utf-8")
        signature = sign_webhook_payload(target["secret"], body)

        delivery = WebhookDelivery(
            id=new_id(),
            webhook_id=target["id"],
            event_type=event_type,
            attempts=0,
            ok=False,
        )

        client = self._http()
        last_status: int | None = None
        last_error: str | None = None
        ok = False

        for attempt in range(1, attempts_limit + 1):
            delivery.attempts = attempt
            try:
                resp = await client.post(
                    target["url"],
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Rework-Event": event_type,
                        "X-Rework-Delivery": delivery.id,
                        "X-Rework-Signature-256": signature,
                    },
                )
                last_status = resp.status_code
                if 200 <= resp.status_code < 300:
                    ok = True
                    last_error = None
                    break
                last_error = f"HTTP {resp.status_code}: {resp.text[:240]}"
            except Exception as exc:
                last_error = str(exc)[:300]

            if attempt < attempts_limit:
                await asyncio.sleep(min(2.0 ** (attempt - 1), 8.0))

        delivery.status_code = last_status
        delivery.ok = ok
        delivery.error = last_error
        delivery.delivered_at = utcnow() if ok else None

        try:
            with self._session_factory() as db:
                db.add(delivery)
                db.commit()
                db.refresh(delivery)
        except Exception:
            logger.exception("Failed to record webhook delivery for %s", target["id"])

        return delivery

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.orm import Session

from rework.models import AgentEvent, utcnow


class EventBroker:
    """In-process fan-out broker for Server-Sent Events (SSE) to connected operator clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[tuple[str, dict[str, Any]] | None]] = set()
        self._closed = False

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        if self._closed:
            return
        data = payload or {}
        dead: list[asyncio.Queue[tuple[str, dict[str, Any]] | None]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait((event_type, data))
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)

    def close(self) -> None:
        self._closed = True
        for q in list(self._subscribers):
            try:
                q.put_nowait(None)
            except asyncio.QueueFull:
                pass
        self._subscribers.clear()

    async def subscribe(self, keepalive_seconds: float = 25.0) -> AsyncIterator[str]:
        q: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue(maxsize=128)
        self._subscribers.add(q)
        try:
            yield "event: connected\ndata: {\"ok\":true}\n\n"
            while not self._closed:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=keepalive_seconds)
                    if item is None:
                        break
                    event_type, data = item
                    yield f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(q)


def enqueue_agent_event(
    db: Session,
    *,
    agent_id: str | None,
    event_type: str,
    issue_id: str | None = None,
    gate_id: str | None = None,
    payload: dict[str, Any] | None = None,
    commit: bool = False,
) -> AgentEvent | None:
    if not agent_id:
        return None
    ev = AgentEvent(
        agent_id=agent_id,
        event_type=event_type,
        issue_id=issue_id,
        gate_id=gate_id,
        payload_json=json.dumps(payload or {}, default=str),
        created_at=utcnow(),
    )
    db.add(ev)
    if commit:
        db.commit()
    return ev

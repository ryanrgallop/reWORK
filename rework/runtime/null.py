from __future__ import annotations

from typing import Any

from rework.runtime.base import AvatarBlob, RuntimeAlert, RuntimeBot
from rework.schemas import RuntimeCapabilitiesOut, ThreadMessageOut


class NullAdapter:
    kind = "none"
    capabilities = RuntimeCapabilitiesOut()

    async def list_bots(self) -> list[RuntimeBot]:
        return []

    async def get_avatar(self, external_agent_id: str) -> AvatarBlob | None:
        return None

    async def get_thread(
        self, external_agent_id: str, thread_id: str | None
    ) -> tuple[str | None, bool, list[ThreadMessageOut], str | None]:
        return thread_id, False, [], None

    async def create_thread(self, external_agent_id: str, title: str) -> str:
        return f"none-{external_agent_id}"

    async def send_message(
        self, external_agent_id: str, thread_id: str, text: str, send_id: str | None = None
    ) -> dict[str, Any]:
        return {"ok": False, "error": "Seat has no live runtime bound"}

    async def stop_run(self, external_agent_id: str, thread_id: str) -> bool:
        return False

    async def list_alerts(self, window_hours: int = 24) -> list[RuntimeAlert]:
        return []

    async def close(self) -> None:
        return None

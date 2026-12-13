from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from rework.schemas import AvatarMeta, RuntimeCapabilitiesOut, ThreadMessageOut


@dataclass
class RuntimeBot:
    external_id: str
    name: str
    role: str
    description: str
    runtime: str
    model: str
    state: Literal["idle", "working", "error"]
    is_chief: bool = False
    color: str | None = None
    main_thread_id: str | None = None
    avatar_has_image: bool = False
    avatar_zoom: float | None = None
    avatar_focus_x: float | None = None
    avatar_focus_y: float | None = None
    routines: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)

    def avatar_meta(self, seat_id: str) -> AvatarMeta:
        return AvatarMeta(
            has_image=self.avatar_has_image,
            url=f"/api/agents/{seat_id}/avatar" if self.avatar_has_image else None,
            zoom=self.avatar_zoom,
            focus_x=self.avatar_focus_x,
            focus_y=self.avatar_focus_y,
        )


@dataclass
class RuntimeAlert:
    runtime_kind: str
    key: str
    kind: str
    external_agent_id: str | None
    thread_id: str | None
    title: str
    body: str
    at_ms: int | None = None


@dataclass
class AvatarBlob:
    content: bytes
    content_type: str


class RuntimeAdapter(Protocol):
    kind: str
    capabilities: RuntimeCapabilitiesOut

    async def list_bots(self) -> list[RuntimeBot]: ...

    async def get_avatar(self, external_agent_id: str) -> AvatarBlob | None: ...

    async def get_thread(
        self, external_agent_id: str, thread_id: str | None
    ) -> tuple[str | None, bool, list[ThreadMessageOut], str | None]: ...

    async def create_thread(self, external_agent_id: str, title: str) -> str: ...

    async def send_message(
        self, external_agent_id: str, thread_id: str, text: str, send_id: str | None = None
    ) -> dict[str, Any]: ...

    async def stop_run(self, external_agent_id: str, thread_id: str) -> bool: ...

    async def list_alerts(self, window_hours: int = 24) -> list[RuntimeAlert]: ...

    async def close(self) -> None: ...

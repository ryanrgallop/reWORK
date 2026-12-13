from __future__ import annotations

from rework.runtime.base import RuntimeAdapter, RuntimeAlert, RuntimeBot
from rework.runtime.null import NullAdapter
from rework.schemas import RuntimeInfoOut


class RuntimeRegistry:
    def __init__(self, adapters: list[RuntimeAdapter] | None = None) -> None:
        self._null = NullAdapter()
        self._adapters: dict[str, RuntimeAdapter] = {"none": self._null}
        for adapter in adapters or []:
            self._adapters[adapter.kind] = adapter

    def register(self, adapter: RuntimeAdapter) -> None:
        self._adapters[adapter.kind] = adapter

    def get(self, kind: str | None) -> RuntimeAdapter:
        if not kind:
            return self._null
        return self._adapters.get(kind, self._null)

    def kinds(self) -> list[str]:
        return [k for k in self._adapters.keys() if k != "none"]

    def all_active(self) -> list[RuntimeAdapter]:
        return [a for k, a in self._adapters.items() if k != "none"]

    async def live_bots_map(self) -> dict[tuple[str, str], RuntimeBot]:
        out: dict[tuple[str, str], RuntimeBot] = {}
        for adapter in self.all_active():
            for bot in await adapter.list_bots():
                out[(adapter.kind, bot.external_id)] = bot
        return out

    async def list_all_alerts(self, window_hours: int = 24) -> list[RuntimeAlert]:
        alerts: list[RuntimeAlert] = []
        for adapter in self.all_active():
            if adapter.capabilities.alerts:
                alerts.extend(await adapter.list_alerts(window_hours=window_hours))
        return alerts

    async def describe_runtimes(self) -> list[RuntimeInfoOut]:
        out: list[RuntimeInfoOut] = []
        for adapter in self.all_active():
            bots = await adapter.list_bots()
            out.append(
                RuntimeInfoOut(
                    kind=adapter.kind,
                    capabilities=adapter.capabilities,
                    discovered_bots=[{"id": b.external_id, "name": b.name} for b in bots],
                )
            )
        return out

    async def close(self) -> None:
        for adapter in self.all_active():
            await adapter.close()

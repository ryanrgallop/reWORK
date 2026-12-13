# Writing a RuntimeAdapter Plugin

`reWORK` works out of the box with any MCP client and outbound webhooks. A `RuntimeAdapter` is optional and adds live chat pass-through, run interruption, runtime alerts, avatars, or bot discovery from an external orchestrator.

## Interface

Implement the async `RuntimeAdapter` protocol in `rework/runtime/base.py`:

```python
from rework.runtime.base import AvatarBlob, RuntimeAlert, RuntimeBot
from rework.schemas import RuntimeCapabilitiesOut, ThreadMessageOut

class MyAdapter:
    kind = "my-runtime"
    capabilities = RuntimeCapabilitiesOut(
        live_chat=True,
        stop_run=True,
        alerts=False,
        routines=False,
        skills=False,
        avatars=False,
    )

    async def list_bots(self) -> list[RuntimeBot]: ...
    async def get_avatar(self, external_agent_id: str) -> AvatarBlob | None: ...
    async def get_thread(self, external_agent_id: str, thread_id: str | None) -> tuple[str | None, bool, list[ThreadMessageOut], str | None]: ...
    async def create_thread(self, external_agent_id: str, title: str) -> str: ...
    async def send_message(self, external_agent_id: str, thread_id: str, text: str, send_id: str | None = None) -> dict: ...
    async def stop_run(self, external_agent_id: str, thread_id: str) -> bool: ...
    async def list_alerts(self, window_hours: int = 24) -> list[RuntimeAlert]: ...
    async def close(self) -> None: ...
```

Only set capability flags to `True` for features your runtime supports. The UI adapts automatically using `/api/runtimes` and per-agent `capabilities`.

## Registering a Plugin

Expose a factory function `factory(settings: Settings) -> RuntimeAdapter` under the `rework.adapters` Python entry-point group in your plugin's `pyproject.toml`:

```toml
[project.entry-points."rework.adapters"]
my-runtime = "my_rework_adapter:create_adapter"
```

Then enable it in reWORK:

```bash
export REWORK_RUNTIMES=my-runtime
rework serve
```

Multiple adapters can be active at once (`REWORK_RUNTIMES=omb,my-runtime`).

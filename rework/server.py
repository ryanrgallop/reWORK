"""Dual-listener uvicorn entrypoint.

- Primary listener (`REWORK_HOST:REWORK_PORT`): UI, REST API, SSE, and `/mcp`
- Optional MCP-only listener (`REWORK_HOST:REWORK_MCP_PORT`): fail-closed `/mcp`
  surface with no UI or operator REST endpoints so host firewalls can fence
  agent accounts to the MCP port only.
"""

from __future__ import annotations

import asyncio

import uvicorn

from rework.config import settings
from rework.main import app
from rework.mcp_server import mcp_only_app


async def serve(
    *,
    host: str | None = None,
    port: int | None = None,
    mcp_port: int | None = None,
) -> None:
    bind_host = host or settings.host
    bind_port = port if port is not None else settings.port
    bind_mcp_port = mcp_port if mcp_port is not None else settings.mcp_port

    settings.host = bind_host
    settings.port = bind_port
    settings.mcp_port = bind_mcp_port
    settings.validate_startup()

    # Keep proxy_headers=False so request.client.host stays the true TCP peer IP for REWORK_TRUSTED_PROXIES checks.
    ui_server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=bind_host,
            port=bind_port,
            log_level="info",
            proxy_headers=False,
            timeout_graceful_shutdown=3,
        )
    )
    if bind_mcp_port <= 0 or bind_mcp_port == bind_port:
        await ui_server.serve()
        return

    mcp_server = uvicorn.Server(
        uvicorn.Config(
            mcp_only_app,
            host=bind_host,
            port=bind_mcp_port,
            lifespan="off",
            log_level="info",
            proxy_headers=False,
            timeout_graceful_shutdown=3,
        )
    )
    # Only the main server owns OS signal handlers so both shut down cleanly together.
    mcp_server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    ui_task = asyncio.create_task(ui_server.serve())
    mcp_task = asyncio.create_task(mcp_server.serve())
    try:
        done, pending = await asyncio.wait(
            {ui_task, mcp_task}, return_when=asyncio.FIRST_COMPLETED
        )
        ui_server.should_exit = True
        mcp_server.should_exit = True
        for task in pending:
            await task
        for task in done:
            task.result()
    finally:
        ui_server.should_exit = True
        mcp_server.should_exit = True


if __name__ == "__main__":
    asyncio.run(serve())

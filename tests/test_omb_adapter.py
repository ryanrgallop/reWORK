from __future__ import annotations

import httpx
import pytest

from rework.runtime.openmausbot import OMBAdapter


@pytest.mark.asyncio
async def test_omb_adapter_caches_bots_and_handles_non_text_kinds():
    bot_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal bot_calls
        if request.url.path == "/api/bots":
            bot_calls += 1
            return httpx.Response(
                200,
                json={
                    "bots": [
                        {
                            "id": "bot-1",
                            "name": "Alpha",
                            "title": "Engineer",
                            "modelSelection": {"instanceId": "gpu-box", "model": "qwen3-coder"},
                            "mainThreadId": "t-main",
                            "tasks": [{"threadId": "t-main", "busy": False}],
                        }
                    ]
                },
            )
        if request.url.path == "/api/routines":
            return httpx.Response(200, json={"routines": []})
        if request.url.path == "/api/bots/bot-1/skills":
            return httpx.Response(200, json={"skills": []})
        if request.url.path == "/api/threads/t-main/messages":
            return httpx.Response(
                200,
                json={
                    "activeLeafId": "m2",
                    "messages": [
                        {"id": "m1", "role": "user", "kind": "text", "text": "Run check"},
                        {"id": "m2", "role": "assistant", "kind": "tool", "tool": "bash", "text": ""},
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(base_url="http://omb.test", transport=httpx.MockTransport(handler))
    adapter = OMBAdapter("http://omb.test", client=client, bot_cache_ttl=10.0)
    try:
        bots = await adapter.list_bots()
        assert len(bots) == 1
        assert bots[0].model == "qwen3-coder"

        tid, busy, messages, _ = await adapter.get_thread("bot-1", None)
        assert tid == "t-main"
        assert busy is False
        assert len(messages) == 2
        assert messages[1].kind == "tool"
        assert messages[1].text == "bash"
        # Second call hit TTL cache instead of refetching /api/bots.
        assert bot_calls == 1
    finally:
        await client.aclose()


def test_resolve_gate_surfaces_runtime_delivery_failure_and_preserves_thread(env):
    c = env["client"]
    registry = env["registry"]

    class FailingSendAdapter(OMBAdapter):
        async def create_thread(self, external_agent_id: str, title: str) -> str:
            return "t-created-1"

        async def send_message(self, external_agent_id: str, thread_id: str, text: str, send_id=None):
            raise RuntimeError("OMB hub unreachable")

    registry.register(FailingSendAdapter("http://omb.test"))

    ws = c.post("/api/workspaces", json={"name": "Ops", "key": "OPS"}).json()
    seat = c.post(
        "/api/agents",
        json={"name": "Bot", "runtime": "omb", "external_agent_id": "ext-1"},
    ).json()
    iss = c.post(
        "/api/issues",
        json={"workspace_id": ws["id"], "title": "Fix nginx", "assignee_agent_id": seat["id"]},
    ).json()

    # Initial thread send failure returns 502 but persists the created thread binding (no orphan!).
    r_send = c.post(f"/api/issues/{iss['key']}/thread/messages", json={"text": "Start now"})
    assert r_send.status_code == 502
    iss_detail = c.get(f"/api/issues/{iss['key']}").json()
    assert iss_detail["active_thread_id"] == "t-created-1"
    assert iss_detail["threads"][0]["status"] == "send_failed"

    # Gate resolution succeeds durably and explicitly reports runtime_delivery.ok == False.
    gate = c.post(
        "/api/gates",
        json={"workspace_id": ws["id"], "issue_id": iss["key"], "title": "Restart proxy?"},
    ).json()
    resolved = c.post(
        f"/api/gates/{gate['id']}/resolve",
        json={"reply": "Approved", "next_status": "in_progress"},
    ).json()
    assert resolved["ok"] is True
    assert resolved["runtime_delivery"]["attempted"] is True
    assert resolved["runtime_delivery"]["ok"] is False
    assert "OMB hub unreachable" in resolved["runtime_delivery"]["error"]

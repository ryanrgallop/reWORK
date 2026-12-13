from __future__ import annotations

import json


def _mcp_rpc(client, token: str | None, method: str, params: dict | None = None, req_id: int = 1):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
    )


def _call_tool(client, token: str, name: str, arguments: dict | None = None):
    resp = _mcp_rpc(client, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    result = body["result"]
    assert not result.get("isError"), result
    if "structuredContent" in result and result["structuredContent"] is not None:
        val = result["structuredContent"]
        return val["result"] if isinstance(val, dict) and list(val.keys()) == ["result"] else val
    text = result["content"][0]["text"]
    return json.loads(text)


def test_mcp_fail_closed_and_new_operational_tools(env):
    c = env["client"]
    ws = c.post("/api/workspaces", json={"name": "Ops", "key": "OPS"}).json()
    seat = c.post("/api/agents", json={"name": "Codex", "can_manage_epics": True}).json()
    tok = c.post(f"/api/agents/{seat['id']}/token").json()["token"]

    # Fail-closed without token or with bogus token.
    assert _mcp_rpc(c, None, "tools/list").status_code == 401
    assert _mcp_rpc(c, "rwk_invalid", "tools/list").status_code == 401

    # Heartbeat updates live presence and model.
    hb = _call_tool(c, tok, "heartbeat", {"state": "working", "model": "gpt-5-codex"})
    assert hb["state"] == "working"
    assert hb["model"] == "gpt-5-codex"
    agents = c.get("/api/agents").json()
    codex = next(a for a in agents if a["id"] == seat["id"])
    assert codex["state"] == "working"
    assert codex["model"] == "gpt-5-codex"
    assert codex["last_seen_at"] is not None

    # Create issue via MCP, raise gate, resolve gate as human, inspect gate & events via MCP.
    iss = _call_tool(c, tok, "create_issue", {"workspace_id": ws["id"], "title": "Deploy API"})
    gate_created = _call_tool(
        c,
        tok,
        "raise_gate",
        {
            "workspace_id": ws["id"],
            "issue_ref": iss["key"],
            "title": "Approve deploy?",
            "kind": "Approval",
            "options": [{"label": "Ship", "next_status": "in_progress", "reply": "Go ahead"}],
        },
    )
    open_gates = _call_tool(c, tok, "list_gates", {"status": "open"})
    assert len(open_gates) == 1
    assert open_gates[0]["id"] == gate_created["id"]

    # Operator resolves gate.
    res = c.post(f"/api/gates/{gate_created['id']}/resolve", json={"option_index": 0})
    assert res.status_code == 200
    assert res.json()["ok"] is True

    # Agent reads resolved gate decision_note via get_gate.
    resolved = _call_tool(c, tok, "get_gate", {"gate_id": gate_created["id"]})
    assert resolved["status"] == "resolved"
    assert resolved["decision_note"] == "Go ahead"

    # Agent consumes and acks queued events.
    events = _call_tool(c, tok, "list_events", {"unread_only": True})
    assert any(e["event_type"] == "gate.resolved" and e["gate_id"] == gate_created["id"] for e in events)
    acked = _call_tool(c, tok, "ack_events", {"event_ids": [e["id"] for e in events]})
    assert acked["acked"] == len(events)
    assert _call_tool(c, tok, "list_events", {"unread_only": True}) == []

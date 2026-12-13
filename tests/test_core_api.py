from __future__ import annotations


def test_workspaces_goals_epics_issues_and_auto_unblock(env):
    c = env["client"]

    # Create and update workspace.
    ws = c.post("/api/workspaces", json={"name": "Engineering", "key": "ENG", "color": "#2563eb"}).json()
    assert ws["key"] == "ENG"
    assert ws["color"] == "#2563eb"
    ws2 = c.patch(f"/api/workspaces/{ws['id']}", json={"name": "Core Eng", "color": "#10b981"}).json()
    assert ws2["name"] == "Core Eng"
    assert ws2["color"] == "#10b981"

    # Goals and epics CRUD.
    goal = c.post("/api/goals", json={"workspace_id": ws["id"], "title": "Ship v1", "target": "Q4"}).json()
    epic = c.post("/api/epics", json={"workspace_id": ws["id"], "goal_id": goal["id"], "name": "Auth"}).json()
    assert epic["key"] == "ENG-E1"

    # Create seats: chief + worker + sub-worker.
    chief = c.post("/api/agents", json={"name": "Chief", "can_manage_epics": True}).json()
    worker = c.post("/api/agents", json={"name": "Worker", "reports_to": chief["id"]}).json()
    sub = c.post("/api/agents", json={"name": "Sub", "reports_to": worker["id"], "can_raise_gates": False}).json()

    chief_tok = c.post(f"/api/agents/{chief['id']}/token").json()["token"]
    worker_tok = c.post(f"/api/agents/{worker['id']}/token").json()["token"]
    sub_tok = c.post(f"/api/agents/{sub['id']}/token").json()["token"]

    # Issue with dependency chain.
    i1 = c.post("/api/issues", json={"workspace_id": ws["id"], "title": "Base task", "assignee_agent_id": worker["id"]}).json()
    i2 = c.post(
        "/api/issues",
        json={"workspace_id": ws["id"], "title": "Blocked task", "assignee_agent_id": sub["id"], "blocked_by": [i1["key"]]},
    ).json()
    assert i1["key"] == "ENG-1"
    assert i2["key"] == "ENG-2"
    assert i2["status"] == "blocked"
    assert i2["blocked_by_keys"] == ["ENG-1"]

    # Unassigned issue permission symmetry: subordinate cannot read OR modify unassigned issue.
    unassigned = c.post("/api/issues", json={"workspace_id": ws["id"], "title": "Unassigned pool"}).json()
    assert c.get(f"/api/issues/{unassigned['key']}", headers={"Authorization": f"Bearer {worker_tok}"}).status_code == 403
    assert c.patch(
        f"/api/issues/{unassigned['key']}",
        json={"title": "Hijacked"},
        headers={"Authorization": f"Bearer {worker_tok}"},
    ).status_code == 403
    assert c.delete(f"/api/issues/{unassigned['key']}", headers={"Authorization": f"Bearer {worker_tok}"}).status_code == 403
    # Top chief CAN read and manage unassigned issues.
    assert c.get(f"/api/issues/{unassigned['key']}", headers={"Authorization": f"Bearer {chief_tok}"}).status_code == 200

    # Subordinate cannot raise gates when can_raise_gates=False.
    assert c.post(
        "/api/gates",
        json={"workspace_id": ws["id"], "issue_id": i2["key"], "title": "Need approval"},
        headers={"Authorization": f"Bearer {sub_tok}"},
    ).status_code == 403

    # Checkout fails while blocked.
    assert c.post(f"/api/issues/{i2['key']}/checkout", json={}, headers={"Authorization": f"Bearer {sub_tok}"}).status_code == 422

    # Completing i1 auto-unblocks i2 and enqueues issue.unblocked event for sub.
    res = c.patch(f"/api/issues/{i1['key']}", json={"status": "done"}, headers={"Authorization": f"Bearer {worker_tok}"}).json()
    assert res["unblocked_keys"] == ["ENG-2"]

    events = c.get("/api/agents/me/events", headers={"Authorization": f"Bearer {sub_tok}"}).json()
    assert any(e["event_type"] == "issue.unblocked" and e["payload"]["unblocked_by"] == "ENG-1" for e in events)

    # Paused seat cannot write.
    assert c.patch(f"/api/agents/{worker['id']}", json={"paused": True}).status_code == 200
    assert c.post(
        f"/api/issues/{i1['key']}/comments",
        json={"body": "Should fail"},
        headers={"Authorization": f"Bearer {worker_tok}"},
    ).status_code == 423

    # Token revoke invalidates agent token immediately.
    assert c.delete(f"/api/agents/{worker['id']}/token").status_code == 200
    assert c.get("/api/whoami", headers={"Authorization": f"Bearer {worker_tok}"}).status_code == 401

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


def test_workspace_scoped_pool_seats_isolation_and_atomic_checkout(env):
    c = env["client"]

    ws_priv = c.post("/api/workspaces", json={"name": "Private", "key": "PRIV"}).json()
    ws_oss = c.post("/api/workspaces", json={"name": "Open Source", "key": "OSS"}).json()

    priv_issue = c.post("/api/issues", json={"workspace_id": ws_priv["id"], "title": "Private financials"}).json()
    oss_1 = c.post("/api/issues", json={"workspace_id": ws_oss["id"], "title": "Build Kor image"}).json()
    oss_2 = c.post("/api/issues", json={"workspace_id": ws_oss["id"], "title": "Build TTS image"}).json()
    oss_blocked = c.post(
        "/api/issues",
        json={"workspace_id": ws_oss["id"], "title": "Waiting on upstream", "status": "blocked"},
    ).json()

    lane1 = c.post("/api/agents", json={"name": "Lane 1", "allowed_workspaces": [ws_oss["id"]]}).json()
    lane2 = c.post("/api/agents", json={"name": "Lane 2", "allowed_workspaces": [ws_oss["id"]]}).json()
    t1 = c.post(f"/api/agents/{lane1['id']}/token").json()["token"]
    t2 = c.post(f"/api/agents/{lane2['id']}/token").json()["token"]
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    # Strictly fenced to OSS workspace: cannot see or touch PRIV.
    assert [w["id"] for w in c.get("/api/workspaces", headers=h1).json()] == [ws_oss["id"]]
    assert c.get(f"/api/issues/{priv_issue['key']}", headers=h1).status_code == 403
    assert c.get(f"/api/issues?workspace_id={ws_priv['id']}", headers=h1).status_code == 403
    assert c.post("/api/issues", json={"workspace_id": ws_priv["id"], "title": "Escape"}, headers=h1).status_code == 403

    # Both lanes see all OSS pool issues.
    assert len(c.get("/api/issues", headers=h1).json()) == 3
    assert len(c.get("/api/issues", headers=h2).json()) == 3

    # Lane 1 checks out unassigned OSS-1; Lane 2 can read it (to check touch set) but cannot steal/modify it.
    co1 = c.post(f"/api/issues/{oss_1['key']}/checkout", json={}, headers=h1)
    assert co1.status_code == 200
    assert co1.json()["checked_out_by"] == lane1["id"]
    assert c.get(f"/api/issues/{oss_1['key']}", headers=h2).status_code == 200
    assert c.post(f"/api/issues/{oss_1['key']}/checkout", json={}, headers=h2).status_code == 403
    assert c.patch(f"/api/issues/{oss_1['key']}", json={"status": "done"}, headers=h2).status_code == 403

    # Lane 2 claims unassigned OSS-2 and unblocks unassigned OSS-3.
    assert c.post(f"/api/issues/{oss_2['key']}/checkout", json={}, headers=h2).status_code == 200
    unb = c.patch(f"/api/issues/{oss_blocked['key']}", json={"status": "todo"}, headers=h2)
    assert unb.status_code == 200
    assert unb.json()["issue"]["status"] == "todo"

    # Follow-up issue created by Lane 1 without assignee stays unassigned in shared pool.
    follow = c.post(
        "/api/issues",
        json={"workspace_id": ws_oss["id"], "title": "Follow-up polish", "status": "backlog"},
        headers=h1,
    ).json()
    assert follow["assignee_agent_id"] is None

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import inspect

from rework.db import make_engine, upgrade_database


LEGACY_V02_SCHEMA = """
CREATE TABLE workspaces (
    id VARCHAR(64) NOT NULL PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    "key" VARCHAR(16) NOT NULL UNIQUE,
    next_issue_number INTEGER NOT NULL,
    next_epic_number INTEGER NOT NULL,
    created_at DATETIME NOT NULL
);
CREATE TABLE agents (
    id VARCHAR(64) NOT NULL PRIMARY KEY,
    slug VARCHAR(64) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL,
    role VARCHAR(160) NOT NULL,
    description TEXT NOT NULL,
    color VARCHAR(32),
    reports_to_id VARCHAR(64),
    can_raise_gates BOOLEAN NOT NULL,
    can_manage_epics BOOLEAN NOT NULL,
    runtime_kind VARCHAR(32) NOT NULL,
    external_agent_id VARCHAR(128),
    api_token_hash VARCHAR(64),
    archived BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE TABLE dismissed_alerts (alert_key VARCHAR(200) NOT NULL PRIMARY KEY, dismissed_at DATETIME NOT NULL);
CREATE TABLE goals (id VARCHAR(64) NOT NULL PRIMARY KEY, workspace_id VARCHAR(64) NOT NULL, title VARCHAR(200) NOT NULL, target TEXT NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE epics (id VARCHAR(64) NOT NULL PRIMARY KEY, workspace_id VARCHAR(64) NOT NULL, goal_id VARCHAR(64), "key" VARCHAR(32) NOT NULL UNIQUE, name VARCHAR(200) NOT NULL, color VARCHAR(32) NOT NULL, owner_agent_id VARCHAR(64), created_at DATETIME NOT NULL);
CREATE TABLE issues (id VARCHAR(64) NOT NULL PRIMARY KEY, workspace_id VARCHAR(64) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE, epic_id VARCHAR(64), "key" VARCHAR(32) NOT NULL UNIQUE, title VARCHAR(300) NOT NULL, description TEXT NOT NULL, issue_type VARCHAR(24) NOT NULL, priority VARCHAR(8) NOT NULL, status VARCHAR(24) NOT NULL, assignee_agent_id VARCHAR(64), checked_out_by VARCHAR(64), checked_out_at DATETIME, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL);
CREATE TABLE issue_threads (id VARCHAR(64) NOT NULL PRIMARY KEY, issue_id VARCHAR(64) NOT NULL REFERENCES issues(id) ON DELETE CASCADE, agent_id VARCHAR(64) NOT NULL, runtime_kind VARCHAR(32) NOT NULL, external_agent_id VARCHAR(128) NOT NULL, external_thread_id VARCHAR(128) NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE issue_comments (id VARCHAR(64) NOT NULL PRIMARY KEY, issue_id VARCHAR(64) NOT NULL REFERENCES issues(id) ON DELETE CASCADE, author_type VARCHAR(16) NOT NULL, author_agent_id VARCHAR(64), body TEXT NOT NULL, created_at DATETIME NOT NULL);
CREATE TABLE issue_dependencies (id VARCHAR(64) NOT NULL PRIMARY KEY, issue_id VARCHAR(64) NOT NULL REFERENCES issues(id) ON DELETE CASCADE, blocked_by_issue_id VARCHAR(64) NOT NULL REFERENCES issues(id) ON DELETE CASCADE);
CREATE TABLE subissues (id VARCHAR(64) NOT NULL PRIMARY KEY, issue_id VARCHAR(64) NOT NULL REFERENCES issues(id) ON DELETE CASCADE, title VARCHAR(300) NOT NULL, done BOOLEAN NOT NULL, position INTEGER NOT NULL);
CREATE TABLE gates (id VARCHAR(64) NOT NULL PRIMARY KEY, workspace_id VARCHAR(64) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE, issue_id VARCHAR(64) REFERENCES issues(id) ON DELETE CASCADE, agent_id VARCHAR(64), kind VARCHAR(40) NOT NULL, title VARCHAR(240) NOT NULL, body TEXT NOT NULL, command TEXT, options_json TEXT NOT NULL, status VARCHAR(24) NOT NULL, decision_note TEXT, created_at DATETIME NOT NULL, resolved_at DATETIME);
"""


def test_legacy_v02_sqlite_auto_adopts_and_upgrades_in_place(tmp_path: Path):
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(LEGACY_V02_SCHEMA)
    conn.execute(
        "INSERT INTO workspaces VALUES ('ops', 'Infrastructure', 'OPS', 12, 3, '2026-12-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO agents VALUES ('chief', 'chief', 'Chief', 'Lead', '', NULL, NULL, 1, 1, 'none', NULL, 'deadbeef', 0, '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO issues VALUES ('i1', 'ops', NULL, 'OPS-11', 'Keep alive', 'desc', 'Task', 'P1', 'todo', 'chief', NULL, NULL, '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO issue_comments VALUES ('c1', 'i1', 'agent', 'chief', 'Important note', '2026-12-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO gates VALUES ('g1', 'ops', 'i1', 'chief', 'Approval', 'Ship?', '', NULL, '[]', 'open', NULL, '2026-12-01 00:00:00', NULL)"
    )
    conn.commit()
    conn.close()

    url = f"sqlite:///{db_file}"
    upgrade_database(database_url=url)
    # Re-running upgrade is idempotent.
    upgrade_database(database_url=url)

    eng = make_engine(url)
    try:
        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {"alembic_version", "app_settings", "operator_keys", "agent_events", "webhooks", "webhook_deliveries"}.issubset(tables)
        ws_cols = {c["name"] for c in insp.get_columns("workspaces")}
        assert {"color", "archived"}.issubset(ws_cols)
        ag_cols = {c["name"] for c in insp.get_columns("agents")}
        assert {"paused", "last_seen_at", "reported_state", "reported_model", "sort_order"}.issubset(ag_cols)
    finally:
        eng.dispose()

    conn = sqlite3.connect(db_file)
    assert conn.execute("SELECT key, next_issue_number, color FROM workspaces WHERE id='ops'").fetchone() == ("OPS", 12, "#64748b")
    assert conn.execute("SELECT api_token_hash, paused FROM agents WHERE id='chief'").fetchone() == ("deadbeef", 0)
    assert conn.execute("SELECT key, title FROM issues WHERE id='i1'").fetchone() == ("OPS-11", "Keep alive")
    assert conn.execute("SELECT body FROM issue_comments WHERE id='c1'").fetchone() == ("Important note",)
    assert conn.execute("SELECT title FROM gates WHERE id='g1'").fetchone() == ("Ship?",)
    conn.close()

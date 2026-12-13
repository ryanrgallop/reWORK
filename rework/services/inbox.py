from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from rework.config import settings
from rework.models import DismissedAlert, Gate, Issue, IssueThread, utcnow
from rework.runtime.registry import RuntimeRegistry
from rework.schemas import GateOption, GateOut, InboxItemOut
from rework.services.agents import find_seat_by_binding


def serialize_gate(db: Session, g: Gate) -> GateOut:
    issue = db.get(Issue, g.issue_id) if g.issue_id else None
    raw_opts = json.loads(g.options_json or "[]")
    options = [GateOption(**o) for o in raw_opts]
    return GateOut(
        id=g.id,
        workspace_id=g.workspace_id,
        issue_id=g.issue_id,
        issue_key=issue.key if issue else None,
        agent_id=g.agent_id or (issue.assignee_agent_id if issue else None),
        kind=g.kind,
        title=g.title,
        body=g.body,
        command=g.command,
        options=options,
        status=g.status,
        decision_note=g.decision_note,
        created_at=g.created_at,
        resolved_at=g.resolved_at,
    )


async def build_inbox(
    db: Session,
    registry: RuntimeRegistry,
    workspace_id: str | None = None,
) -> list[InboxItemOut]:
    items: list[InboxItemOut] = []

    gate_q = db.query(Gate).filter(Gate.status == "open")
    if workspace_id and workspace_id != "all":
        gate_q = gate_q.filter(Gate.workspace_id == workspace_id)
    for g in gate_q.order_by(Gate.created_at.desc()).all():
        issue = db.get(Issue, g.issue_id) if g.issue_id else None
        raw_opts = json.loads(g.options_json or "[]")
        options = (
            [GateOption(**o) for o in raw_opts]
            if raw_opts
            else [
                GateOption(label="Approve", next_status="todo", reply="Approved."),
                GateOption(label="Hold", next_status="backlog", reply="Moved to Backlog."),
            ]
        )
        items.append(
            InboxItemOut(
                id=f"gate:{g.id}",
                source="bot_gate",
                kind=g.kind,
                workspace_id=g.workspace_id,
                issue_id=g.issue_id,
                issue_key=issue.key if issue else None,
                agent_id=g.agent_id or (issue.assignee_agent_id if issue else None),
                thread_id=None,
                title=g.title,
                body=g.body,
                command=g.command,
                options=options,
                created_at=g.created_at,
            )
        )

    dismissed = {row[0] for row in db.query(DismissedAlert.alert_key).all()}
    for alert in await registry.list_all_alerts(window_hours=settings.today_window_hours):
        if alert.key in dismissed:
            continue
        seat = find_seat_by_binding(db, alert.runtime_kind, alert.external_agent_id)
        linked_issue = None
        if alert.thread_id:
            binding = (
                db.query(IssueThread)
                .filter(
                    IssueThread.runtime_kind == alert.runtime_kind,
                    IssueThread.external_thread_id == alert.thread_id,
                )
                .first()
            )
            if binding:
                linked_issue = db.get(Issue, binding.issue_id)
        if workspace_id and workspace_id != "all" and linked_issue and linked_issue.workspace_id != workspace_id:
            continue
        created = (
            datetime.fromtimestamp(alert.at_ms / 1000.0, tz=timezone.utc)
            if alert.at_ms
            else None
        )
        items.append(
            InboxItemOut(
                id=f"alert:{alert.key}",
                source="runtime_alert",
                kind=alert.kind,
                workspace_id=linked_issue.workspace_id if linked_issue else None,
                issue_id=linked_issue.id if linked_issue else None,
                issue_key=linked_issue.key if linked_issue else None,
                agent_id=seat.id if seat else None,
                thread_id=alert.thread_id,
                title=alert.title,
                body=alert.body,
                options=[
                    GateOption(label="Create issue"),
                    GateOption(label="Dismiss"),
                ],
                created_at=created,
            )
        )

    issue_q = db.query(Issue)
    if workspace_id and workspace_id != "all":
        issue_q = issue_q.filter(Issue.workspace_id == workspace_id)

    for iss in issue_q.filter(Issue.status == "in_review").order_by(Issue.updated_at.desc()).all():
        items.append(
            InboxItemOut(
                id=f"review:{iss.id}",
                source="board_review",
                kind="In Review",
                workspace_id=iss.workspace_id,
                issue_id=iss.id,
                issue_key=iss.key,
                agent_id=iss.assignee_agent_id,
                thread_id=None,
                title=f"Review {iss.key}: {iss.title}",
                body=iss.description or "Marked In Review and awaiting review.",
                options=[
                    GateOption(label="Approve & Done", next_status="done"),
                    GateOption(label="Back to In Progress", next_status="in_progress"),
                ],
                created_at=iss.updated_at,
            )
        )

    stale_cutoff = utcnow() - timedelta(days=settings.stale_days)
    stale_q = issue_q.filter(
        Issue.status.in_(["todo", "in_progress", "blocked"]),
        Issue.updated_at < stale_cutoff,
    )
    for iss in stale_q.order_by(Issue.updated_at.asc()).all():
        updated = iss.updated_at if iss.updated_at.tzinfo else iss.updated_at.replace(tzinfo=timezone.utc)
        days = max(1, (utcnow() - updated).days)
        items.append(
            InboxItemOut(
                id=f"stale:{iss.id}",
                source="board_stale",
                kind=f"Stale {days}d",
                workspace_id=iss.workspace_id,
                issue_id=iss.id,
                issue_key=iss.key,
                agent_id=iss.assignee_agent_id,
                thread_id=None,
                title=f"{iss.key} untouched for {days}d: {iss.title}",
                body="Keep active, park in Backlog, or close.",
                options=[
                    GateOption(label="Keep active"),
                    GateOption(label="Backlog", next_status="backlog"),
                    GateOption(label="Close", next_status="done"),
                ],
                created_at=iss.updated_at,
            )
        )

    return items

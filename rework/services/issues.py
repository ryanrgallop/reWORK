from __future__ import annotations

from sqlalchemy import func, update
from sqlalchemy.orm import Session, selectinload

from rework.events import enqueue_agent_event
from rework.models import (
    AgentSeat,
    Issue,
    IssueComment,
    IssueDependency,
    IssueThread,
    Subissue,
    Workspace,
    utcnow,
)
from rework.schemas import (
    IssueCommentOut,
    IssueCreate,
    IssueOut,
    IssueThreadSummaryOut,
    IssueUpdate,
    SubissueOut,
)


def find_issue(db: Session, ref: str, *, with_details: bool = False) -> Issue | None:
    q = db.query(Issue)
    if with_details:
        q = q.options(
            selectinload(Issue.subissues),
            selectinload(Issue.comments),
            selectinload(Issue.threads),
        )
    found = q.filter(Issue.id == ref).first()
    if found:
        return found
    return q.filter(Issue.key == ref.upper()).first()


def next_workspace_key(db: Session, workspace_id: str, *, kind: str = "issue") -> tuple[str, str]:
    """Atomically increment and return a workspace's next sequential key (SQLite 3.35+ & Postgres)."""
    col = Workspace.next_issue_number if kind == "issue" else Workspace.next_epic_number
    stmt = (
        update(Workspace)
        .where(Workspace.id == workspace_id)
        .values({col.key: col + 1})
        .returning(Workspace.key, col)
    )
    row = db.execute(stmt).first()
    if not row:
        raise ValueError("Workspace not found")
    ws_key, after_inc = row
    allocated = int(after_inc) - 1
    if kind == "epic":
        return ws_key, f"{ws_key}-E{allocated}"
    return ws_key, f"{ws_key}-{allocated}"


def get_active_thread_binding(db: Session, issue: Issue) -> IssueThread | None:
    if not issue.assignee_agent_id:
        return None
    seat = db.get(AgentSeat, issue.assignee_agent_id)
    if not seat or seat.runtime_kind == "none" or not seat.external_agent_id:
        return None
    return (
        db.query(IssueThread)
        .filter(
            IssueThread.issue_id == issue.id,
            IssueThread.agent_id == seat.id,
            IssueThread.runtime_kind == seat.runtime_kind,
            IssueThread.external_agent_id == seat.external_agent_id,
        )
        .first()
    )


def serialize_issues(db: Session, issues: list[Issue], *, include_details: bool = False) -> list[IssueOut]:
    if not issues:
        return []
    issue_ids = [i.id for i in issues]

    # Batch load dependencies + blocker keys
    dep_rows = db.query(IssueDependency).filter(IssueDependency.issue_id.in_(issue_ids)).all()
    deps_by_issue: dict[str, list[str]] = {}
    all_blocker_ids: set[str] = set()
    for d in dep_rows:
        deps_by_issue.setdefault(d.issue_id, []).append(d.blocked_by_issue_id)
        all_blocker_ids.add(d.blocked_by_issue_id)

    blocker_key_map: dict[str, str] = {}
    if all_blocker_ids:
        for bid, bkey in db.query(Issue.id, Issue.key).filter(Issue.id.in_(all_blocker_ids)).all():
            blocker_key_map[bid] = bkey

    # Batch load seats for active thread matching
    assignee_ids = {i.assignee_agent_id for i in issues if i.assignee_agent_id}
    seat_map: dict[str, AgentSeat] = {}
    if assignee_ids:
        for s in db.query(AgentSeat).filter(AgentSeat.id.in_(assignee_ids)).all():
            seat_map[s.id] = s

    # Batch load threads
    thread_rows = db.query(IssueThread).filter(IssueThread.issue_id.in_(issue_ids)).order_by(IssueThread.created_at.asc()).all()
    threads_by_issue: dict[str, list[IssueThread]] = {}
    for t in thread_rows:
        threads_by_issue.setdefault(t.issue_id, []).append(t)

    # Batch counts for list mode
    comment_counts: dict[str, int] = {}
    subissue_stats: dict[str, tuple[int, int]] = {}
    if not include_details:
        for iid, cnt in (
            db.query(IssueComment.issue_id, func.count(IssueComment.id))
            .filter(IssueComment.issue_id.in_(issue_ids))
            .group_by(IssueComment.issue_id)
            .all()
        ):
            comment_counts[iid] = int(cnt)
        for iid, done_flag, cnt in (
            db.query(Subissue.issue_id, Subissue.done, func.count(Subissue.id))
            .filter(Subissue.issue_id.in_(issue_ids))
            .group_by(Subissue.issue_id, Subissue.done)
            .all()
        ):
            prev_done, prev_total = subissue_stats.get(iid, (0, 0))
            subissue_stats[iid] = (prev_done + (int(cnt) if done_flag else 0), prev_total + int(cnt))

    out: list[IssueOut] = []
    for issue in issues:
        blocker_ids = deps_by_issue.get(issue.id, [])
        blocker_keys = [blocker_key_map[bid] for bid in blocker_ids if bid in blocker_key_map]

        seat = seat_map.get(issue.assignee_agent_id) if issue.assignee_agent_id else None
        issue_threads = threads_by_issue.get(issue.id, [])
        active_thread: IssueThread | None = None
        if seat and seat.runtime_kind != "none" and seat.external_agent_id:
            for t in issue_threads:
                if (
                    t.agent_id == seat.id
                    and t.runtime_kind == seat.runtime_kind
                    and t.external_agent_id == seat.external_agent_id
                ):
                    active_thread = t
                    break

        if include_details:
            subissues = [
                SubissueOut(id=s.id, title=s.title, done=s.done, position=s.position)
                for s in issue.subissues
            ]
            sub_done = sum(1 for s in subissues if s.done)
            sub_total = len(subissues)
            comments = [
                IssueCommentOut(
                    id=c.id,
                    author_type=c.author_type,  # type: ignore[arg-type]
                    author_agent_id=c.author_agent_id,
                    body=c.body,
                    created_at=c.created_at,
                )
                for c in issue.comments
            ]
            comment_count = len(comments)
            thread_summaries = [
                IssueThreadSummaryOut(
                    id=t.id,
                    agent_id=t.agent_id,
                    runtime_kind=t.runtime_kind,
                    external_thread_id=t.external_thread_id,
                    status=t.status,
                    created_at=t.created_at,
                )
                for t in issue_threads
            ]
        else:
            subissues = []
            sub_done, sub_total = subissue_stats.get(issue.id, (0, 0))
            comments = []
            comment_count = comment_counts.get(issue.id, 0)
            thread_summaries = []

        out.append(
            IssueOut(
                id=issue.id,
                workspace_id=issue.workspace_id,
                epic_id=issue.epic_id,
                key=issue.key,
                title=issue.title,
                description=issue.description,
                issue_type=issue.issue_type,  # type: ignore[arg-type]
                priority=issue.priority,  # type: ignore[arg-type]
                status=issue.status,  # type: ignore[arg-type]
                assignee_agent_id=issue.assignee_agent_id,
                active_thread_id=active_thread.external_thread_id if active_thread else None,
                active_runtime_kind=active_thread.runtime_kind if active_thread else None,
                checked_out_by=issue.checked_out_by,
                blocked_by=blocker_ids,
                blocked_by_keys=blocker_keys,
                subissues=subissues,
                subissue_done=sub_done,
                subissue_total=sub_total,
                comments=comments,
                comment_count=comment_count,
                threads=thread_summaries,
                created_at=issue.created_at,
                updated_at=issue.updated_at,
            )
        )
    return out


def serialize_issue(db: Session, issue: Issue, *, include_details: bool = True) -> IssueOut:
    return serialize_issues(db, [issue], include_details=include_details)[0]


def add_comment(
    db: Session,
    issue: Issue,
    body: str,
    *,
    author_type: str = "user",
    author_agent_id: str | None = None,
    commit: bool = True,
) -> IssueComment:
    comment = IssueComment(
        issue_id=issue.id,
        author_type=author_type,
        author_agent_id=author_agent_id,
        body=body.strip(),
    )
    db.add(comment)
    issue.updated_at = utcnow()
    if commit:
        db.commit()
        db.refresh(comment)
    return comment


def has_unresolved_blockers(db: Session, issue_id: str) -> list[str]:
    deps = db.query(IssueDependency).filter(IssueDependency.issue_id == issue_id).all()
    if not deps:
        return []
    blocker_ids = [d.blocked_by_issue_id for d in deps]
    open_blockers = (
        db.query(Issue.key)
        .filter(Issue.id.in_(blocker_ids), Issue.status != "done")
        .all()
    )
    return [row[0] for row in open_blockers]


def auto_unblock_dependents(db: Session, completed_issue: Issue) -> list[Issue]:
    dep_rows = (
        db.query(IssueDependency)
        .filter(IssueDependency.blocked_by_issue_id == completed_issue.id)
        .all()
    )
    unblocked: list[Issue] = []
    for dep in dep_rows:
        child = db.get(Issue, dep.issue_id)
        if not child or child.status != "blocked":
            continue
        if not has_unresolved_blockers(db, child.id):
            child.status = "todo"
            child.updated_at = utcnow()
            add_comment(
                db,
                child,
                f"Auto-unblocked after {completed_issue.key} was marked Done.",
                author_type="system",
                commit=False,
            )
            enqueue_agent_event(
                db,
                agent_id=child.assignee_agent_id,
                event_type="issue.unblocked",
                issue_id=child.id,
                payload={"issue_key": child.key, "unblocked_by": completed_issue.key},
            )
            unblocked.append(child)
    return unblocked


def create_issue(db: Session, payload: IssueCreate) -> Issue:
    _, issue_key = next_workspace_key(db, payload.workspace_id, kind="issue")

    valid_blockers: list[Issue] = []
    for bref in dict.fromkeys(payload.blocked_by):
        found = find_issue(db, bref)
        if found:
            valid_blockers.append(found)

    open_blockers = [b for b in valid_blockers if b.status != "done"]
    initial_status = "blocked" if open_blockers else payload.status

    issue = Issue(
        workspace_id=payload.workspace_id,
        epic_id=payload.epic_id,
        key=issue_key,
        title=payload.title.strip(),
        description=payload.description,
        issue_type=payload.issue_type,
        priority=payload.priority,
        status=initial_status,
        assignee_agent_id=payload.assignee_agent_id,
    )
    db.add(issue)
    db.flush()

    for b in valid_blockers:
        db.add(IssueDependency(issue_id=issue.id, blocked_by_issue_id=b.id))

    if issue.assignee_agent_id:
        enqueue_agent_event(
            db,
            agent_id=issue.assignee_agent_id,
            event_type="issue.assigned",
            issue_id=issue.id,
            payload={"issue_key": issue.key, "title": issue.title, "status": issue.status},
        )

    db.commit()
    db.refresh(issue)
    return issue


def update_issue(db: Session, issue: Issue, payload: IssueUpdate) -> tuple[Issue, list[Issue]]:
    prev_assignee = issue.assignee_agent_id
    prev_status = issue.status
    data = payload.model_dump(exclude_unset=True)
    blocked_by = data.pop("blocked_by", None)
    touch = data.pop("touch", False)

    for field, value in data.items():
        if field == "title" and isinstance(value, str):
            value = value.strip()
        setattr(issue, field, value)

    if blocked_by is not None:
        db.query(IssueDependency).filter(IssueDependency.issue_id == issue.id).delete()
        for bref in dict.fromkeys(blocked_by):
            found = find_issue(db, bref)
            if found and found.id != issue.id:
                db.add(IssueDependency(issue_id=issue.id, blocked_by_issue_id=found.id))
        db.flush()

    if issue.status == "done":
        issue.checked_out_by = None
        issue.checked_out_at = None

    if touch or data or blocked_by is not None:
        issue.updated_at = utcnow()

    if issue.assignee_agent_id and issue.assignee_agent_id != prev_assignee:
        enqueue_agent_event(
            db,
            agent_id=issue.assignee_agent_id,
            event_type="issue.assigned",
            issue_id=issue.id,
            payload={"issue_key": issue.key, "title": issue.title, "status": issue.status},
        )
    elif issue.assignee_agent_id and issue.status == "in_progress" and prev_status != "in_progress":
        enqueue_agent_event(
            db,
            agent_id=issue.assignee_agent_id,
            event_type="issue.started",
            issue_id=issue.id,
            payload={"issue_key": issue.key, "title": issue.title},
        )

    unblocked: list[Issue] = []
    if issue.status == "done":
        db.flush()
        unblocked = auto_unblock_dependents(db, issue)

    db.commit()
    db.refresh(issue)
    return issue, unblocked

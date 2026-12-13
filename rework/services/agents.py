from __future__ import annotations

import json
import re
import secrets
from datetime import timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from rework.auth import Actor, hash_token
from rework.config import settings
from rework.models import AgentSeat, Issue, utcnow
from rework.runtime.base import RuntimeBot
from rework.runtime.registry import RuntimeRegistry
from rework.schemas import AgentOut, AgentState, AvatarMeta


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return base or "agent"


def mint_seat_token(db: Session, seat: AgentSeat) -> str:
    raw = f"rwk_{secrets.token_urlsafe(32)}"
    now = utcnow()
    seat.api_token_hash = hash_token(raw)
    seat.token_created_at = now
    seat.token_last_used_at = None
    seat.updated_at = now
    db.commit()
    return raw


def revoke_seat_token(db: Session, seat: AgentSeat) -> None:
    seat.api_token_hash = None
    seat.token_created_at = None
    seat.updated_at = utcnow()
    db.commit()


def record_heartbeat(
    db: Session,
    seat: AgentSeat,
    *,
    state: str,
    model: str | None = None,
) -> AgentSeat:
    now = utcnow()
    seat.last_seen_at = now
    seat.reported_state = state
    if model is not None:
        seat.reported_model = model.strip() or None
    seat.updated_at = now
    db.commit()
    db.refresh(seat)
    return seat


def resolve_seat(db: Session, ref: str | None) -> AgentSeat | None:
    if not ref:
        return None
    return (
        db.get(AgentSeat, ref)
        or db.query(AgentSeat).filter(AgentSeat.slug == ref.lower()).first()
        or db.query(AgentSeat).filter(AgentSeat.name == ref).first()
    )


def find_seat_by_binding(db: Session, runtime_kind: str, external_agent_id: str | None) -> AgentSeat | None:
    if not external_agent_id:
        return None
    return (
        db.query(AgentSeat)
        .filter(
            AgentSeat.runtime_kind == runtime_kind,
            AgentSeat.external_agent_id == external_agent_id,
            AgentSeat.archived.is_(False),
        )
        .first()
    )


def is_top_chief(seat: AgentSeat) -> bool:
    return seat.reports_to_id is None and seat.can_manage_epics


def descendant_seat_ids(db: Session, root_seat_id: str) -> set[str]:
    all_seats = db.query(AgentSeat).filter(AgentSeat.archived.is_(False)).all()
    children_map: dict[str | None, list[str]] = {}
    for s in all_seats:
        children_map.setdefault(s.reports_to_id, []).append(s.id)

    visited: set[str] = set()
    stack = list(children_map.get(root_seat_id, []))
    while stack:
        cur = stack.pop()
        if cur in visited or cur == root_seat_id:
            continue
        visited.add(cur)
        stack.extend(children_map.get(cur, []))
    return visited


def manageable_seat_ids(db: Session, caller: AgentSeat) -> set[str]:
    allowed = {caller.id} | descendant_seat_ids(db, caller.id)
    if is_top_chief(caller):
        for s in db.query(AgentSeat).filter(AgentSeat.archived.is_(False)).all():
            allowed.add(s.id)
    return allowed


def can_manage_seat(db: Session, actor: Actor, target_seat_id: str | None) -> bool:
    if actor.kind == "human":
        return True
    assert actor.seat is not None
    if target_seat_id is None:
        return is_top_chief(actor.seat)
    return target_seat_id in manageable_seat_ids(db, actor.seat)


def seat_allowed_workspaces(seat: AgentSeat | None) -> list[str] | None:
    """None means unrestricted across all workspaces; a list fences the seat to those workspace IDs."""
    if seat is None or not seat.allowed_workspaces_json:
        return None
    try:
        raw = json.loads(seat.allowed_workspaces_json)
    except Exception:
        return None
    if not isinstance(raw, list) or len(raw) == 0:
        return None
    return [str(w).strip() for w in raw if str(w).strip()]


def encode_allowed_workspaces(workspaces: list[str] | None) -> str | None:
    if not workspaces:
        return None
    cleaned = list(dict.fromkeys(str(w).strip() for w in workspaces if str(w).strip()))
    return json.dumps(cleaned) if cleaned else None


def actor_allowed_workspaces(actor: Actor) -> set[str] | None:
    if actor.kind == "human":
        return None
    ws = seat_allowed_workspaces(actor.seat)
    return set(ws) if ws is not None else None


def assert_can_access_workspace(actor: Actor, workspace_id: str) -> None:
    allowed = actor_allowed_workspaces(actor)
    if allowed is not None and workspace_id not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: this agent seat is not permitted to access this workspace",
        )


def readable_seat_ids(db: Session, actor: Actor) -> set[str] | None:
    """None means unrestricted (human, top chief, or workspace-scoped pool seat within its workspaces)."""
    if actor.kind == "human":
        return None
    assert actor.seat is not None
    if is_top_chief(actor.seat):
        return None
    if seat_allowed_workspaces(actor.seat) is not None:
        return None
    return manageable_seat_ids(db, actor.seat)


def assert_can_read_issue(db: Session, actor: Actor, issue: Issue) -> None:
    assert_can_access_workspace(actor, issue.workspace_id)
    allowed = readable_seat_ids(db, actor)
    if allowed is None:
        return
    if issue.assignee_agent_id is None or issue.assignee_agent_id not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: agents can only read their own issues and those of seats below them",
        )


def assert_can_manage_seat(db: Session, actor: Actor, target_seat_id: str | None) -> None:
    if actor.kind == "human":
        return
    assert actor.seat is not None
    if target_seat_id is None and seat_allowed_workspaces(actor.seat) is not None:
        return
    if not can_manage_seat(db, actor, target_seat_id):
        raise HTTPException(
            status_code=403,
            detail="Permission denied: agents can only manage their own work and seats below them in the org tree",
        )


def assert_can_manage_issue(db: Session, actor: Actor, issue: Issue, new_assignee_id: str | None = None) -> None:
    if actor.kind == "human":
        return
    assert actor.seat is not None
    assert_can_access_workspace(actor, issue.workspace_id)
    if is_top_chief(actor.seat):
        return
    allowed = manageable_seat_ids(db, actor.seat)
    is_pool_seat = seat_allowed_workspaces(actor.seat) is not None
    if issue.assignee_agent_id is None:
        if not is_pool_seat:
            raise HTTPException(
                status_code=403,
                detail="Permission denied: cannot modify an unassigned issue or one owned by a peer or higher-tier agent",
            )
    elif issue.assignee_agent_id not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: cannot modify an unassigned issue or one owned by a peer or higher-tier agent",
        )
    if new_assignee_id is not None and new_assignee_id not in allowed:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: cannot assign an issue to a peer or higher-tier agent",
        )


def assert_can_manage_epics(actor: Actor) -> None:
    if actor.kind == "human":
        return
    if not actor.seat or not actor.seat.can_manage_epics:
        raise HTTPException(status_code=403, detail="Permission denied: only chiefs can manage goals and epics")


def assert_can_raise_gates(actor: Actor) -> None:
    if actor.kind == "human":
        return
    if not actor.seat or not actor.seat.can_raise_gates:
        raise HTTPException(
            status_code=403,
            detail="Permission denied: this agent cannot raise Inbox gates directly (mark the issue blocked instead)",
        )


def assert_no_hierarchy_cycle(db: Session, seat_id: str, new_reports_to_id: str | None) -> None:
    if new_reports_to_id is None:
        return
    if new_reports_to_id == seat_id:
        raise HTTPException(status_code=400, detail="An agent cannot report to itself")
    if new_reports_to_id in descendant_seat_ids(db, seat_id):
        raise HTTPException(status_code=400, detail="Reporting line would create a cycle")


async def sync_seats_from_registry(db: Session, registry: RuntimeRegistry) -> int:
    created_or_bound = 0
    discovered: list[RuntimeBot] = []
    for adapter in registry.all_active():
        discovered.extend(await adapter.list_bots())

    seats_by_slug: dict[str, AgentSeat] = {s.slug: s for s in db.query(AgentSeat).all()}
    seats_by_binding: dict[tuple[str, str], AgentSeat] = {
        (s.runtime_kind, s.external_agent_id): s
        for s in seats_by_slug.values()
        if s.external_agent_id
    }

    for bot in discovered:
        key = (bot.runtime, bot.external_id)
        slug = slugify(bot.name)
        seat = seats_by_binding.get(key) or seats_by_slug.get(slug)
        if seat is None:
            seat = AgentSeat(
                id=slug,
                slug=slug,
                name=bot.name,
                role=bot.role,
                description=bot.description,
                color=bot.color,
                can_raise_gates=True,
                can_manage_epics=bot.is_chief,
                runtime_kind=bot.runtime,
                external_agent_id=bot.external_id,
            )
            db.add(seat)
            seats_by_slug[slug] = seat
            seats_by_binding[key] = seat
            created_or_bound += 1
        elif seat.external_agent_id is None and seat.runtime_kind in ("none", bot.runtime):
            seat.runtime_kind = bot.runtime
            seat.external_agent_id = bot.external_id
            created_or_bound += 1

    if created_or_bound:
        db.commit()
    return created_or_bound


def _effective_state_and_model(seat: AgentSeat, live: RuntimeBot | None) -> tuple[AgentState, str]:
    if seat.runtime_kind == "human":
        return "idle", "human"
    if seat.paused:
        model = live.model if live else (seat.reported_model or ("mcp" if seat.api_token_hash else "unbound"))
        return "paused", model
    if live is not None:
        return live.state, live.model
    if seat.last_seen_at is not None:
        seen = seat.last_seen_at if seat.last_seen_at.tzinfo else seat.last_seen_at.replace(tzinfo=timezone.utc)
        fresh = (utcnow() - seen) <= timedelta(seconds=settings.heartbeat_stale_seconds)
        if fresh and seat.reported_state in ("idle", "working", "error"):
            return seat.reported_state, seat.reported_model or "mcp"  # type: ignore[return-value]
        return "idle", seat.reported_model or "mcp"
    if seat.runtime_kind == "none":
        if seat.api_token_hash:
            return "idle", seat.reported_model or "mcp"
        return "unbound", "unbound"
    return "offline", "offline"


async def serialize_agents(db: Session, registry: RuntimeRegistry) -> list[AgentOut]:
    seats = db.query(AgentSeat).filter(AgentSeat.archived.is_(False)).all()
    live_map = await registry.live_bots_map()

    out: list[AgentOut] = []
    for seat in seats:
        adapter = registry.get(seat.runtime_kind)
        live = (
            live_map.get((seat.runtime_kind, seat.external_agent_id))
            if seat.external_agent_id
            else None
        )
        state, model = _effective_state_and_model(seat, live)
        out.append(
            AgentOut(
                id=seat.id,
                slug=seat.slug,
                name=seat.name,
                role=seat.role or (live.role if live else ""),
                description=seat.description or (live.description if live else ""),
                runtime=seat.runtime_kind,
                external_agent_id=seat.external_agent_id,
                model=model,
                state=state,
                paused=seat.paused,
                last_seen_at=seat.last_seen_at,
                reports_to=seat.reports_to_id,
                can_raise_gates=seat.can_raise_gates,
                can_manage_epics=seat.can_manage_epics,
                allowed_workspaces=seat_allowed_workspaces(seat),
                has_token=bool(seat.api_token_hash),
                token_created_at=seat.token_created_at,
                token_last_used_at=seat.token_last_used_at,
                sort_order=seat.sort_order,
                color=seat.color or (live.color if live else None),
                main_thread_id=live.main_thread_id if live else None,
                avatar=live.avatar_meta(seat.id) if live else AvatarMeta(),
                capabilities=adapter.capabilities,
                routines_count=len(live.routines) if live else 0,
                routines=live.routines if live else [],
                skills_count=len(live.skills) if live else 0,
                skills=live.skills if live else [],
            )
        )

    out.sort(key=lambda a: (-1 if a.runtime == "human" else a.sort_order, a.name.lower()))
    return out

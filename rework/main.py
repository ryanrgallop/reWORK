from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from rework import __version__
from rework.auth import (
    Actor,
    assert_not_paused,
    clear_session_cookie,
    hash_password,
    mint_operator_key,
    resolve_request_actor,
    set_session_cookie,
    verify_password,
)
from rework.config import Settings, settings
from rework.db import SessionLocal, engine, get_db, upgrade_database
from rework.events import EventBroker, enqueue_agent_event
from rework.mcp_server import attach as attach_mcp, ensure_fresh_session_manager
from rework.models import (
    AgentEvent,
    AgentSeat,
    DismissedAlert,
    Epic,
    Gate,
    Goal,
    Issue,
    IssueThread,
    OperatorKey,
    Subissue,
    Webhook,
    WebhookDelivery,
    Workspace,
    utcnow,
)
from rework.runtime import build_runtime_registry
from rework.runtime.registry import RuntimeRegistry
from rework.schemas import (
    AckEventsIn,
    AgentCreate,
    AgentEventOut,
    AgentOut,
    AgentUpdate,
    AuthStatusOut,
    EpicCreate,
    EpicOut,
    EpicUpdate,
    GateCreate,
    GateOut,
    GateResolve,
    GateResolveOut,
    GoalCreate,
    GoalOut,
    GoalUpdate,
    HeartbeatIn,
    InboxItemOut,
    IssueCheckout,
    IssueCommentCreate,
    IssueCommentOut,
    IssueCreate,
    IssueOut,
    IssueUpdate,
    LoginIn,
    OperatorKeyCreateIn,
    OperatorKeyMintOut,
    OperatorKeyOut,
    PasswordChangeIn,
    RuntimeCapabilitiesOut,
    RuntimeDeliveryOut,
    RuntimeInfoOut,
    SendMessageIn,
    SettingsUpdateIn,
    SetupIn,
    SubissueCreate,
    SubissueOut,
    SubissueUpdate,
    ThreadViewOut,
    TokenMintOut,
    WebhookCreateIn,
    WebhookDeliveryOut,
    WebhookMintOut,
    WebhookOut,
    WebhookUpdateIn,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)
from rework.services.agents import (
    actor_allowed_workspaces,
    assert_can_access_workspace,
    assert_can_manage_epics,
    assert_can_manage_issue,
    assert_can_manage_seat,
    assert_can_raise_gates,
    assert_can_read_issue,
    assert_no_hierarchy_cycle,
    encode_allowed_workspaces,
    manageable_seat_ids,
    mint_seat_token,
    readable_seat_ids,
    record_heartbeat,
    resolve_seat,
    revoke_seat_token,
    seat_allowed_workspaces,
    serialize_agents,
    slugify,
    sync_seats_from_registry,
)
from rework.services.inbox import build_inbox, serialize_gate
from rework.services.issues import (
    add_comment,
    create_issue,
    find_issue,
    get_active_thread_binding,
    has_unresolved_blockers,
    next_workspace_key,
    serialize_issue,
    serialize_issues,
    update_issue,
)
from rework.services.settings import (
    ensure_owner_seat,
    get_owner_name,
    get_setting,
    is_setup_required,
    set_setting,
)
from rework.webhooks import WebhookDispatcher, generate_webhook_secret


def get_settings() -> Settings:
    return getattr(app.state, "settings", settings)


def get_registry() -> RuntimeRegistry:
    reg = getattr(app.state, "registry", None)
    if reg is None:
        reg = build_runtime_registry(get_settings())
        app.state.registry = reg
    return reg


def get_broker() -> EventBroker:
    broker = getattr(app.state, "broker", None)
    if broker is None:
        broker = EventBroker()
        app.state.broker = broker
    return broker


def get_webhooks() -> WebhookDispatcher:
    wh = getattr(app.state, "webhooks", None)
    if wh is None:
        wh = WebhookDispatcher(SessionLocal)
        app.state.webhooks = wh
    return wh


def get_actor(
    request: Request,
    db: Session = Depends(get_db),
    cfg: Settings = Depends(get_settings),
) -> Actor:
    actor = resolve_request_actor(request, db, cfg)
    assert actor is not None
    return actor


def require_human(actor: Actor) -> None:
    if actor.kind != "human":
        raise HTTPException(status_code=403, detail="Operator access required")


def require_agent(actor: Actor) -> AgentSeat:
    if actor.kind != "agent" or actor.seat is None:
        raise HTTPException(status_code=403, detail="Agent seat token required")
    return actor.seat


def _mcp_url_hint(request: Request, cfg: Settings) -> str:
    if cfg.mcp_port and cfg.mcp_port != cfg.port:
        return f"http://{cfg.host}:{cfg.mcp_port}/mcp"
    if cfg.public_url:
        return f"{cfg.public_url.rstrip('/')}/mcp"
    base = str(request.base_url).rstrip("/")
    return f"{base}/mcp"


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    cfg = getattr(app_instance.state, "settings", settings)
    cfg.validate_startup()
    if cfg.auto_migrate:
        upgrade_database(target_engine=engine)
    registry = getattr(app_instance.state, "registry", None)
    if registry is None:
        registry = build_runtime_registry(cfg)
        app_instance.state.registry = registry
    if not hasattr(app_instance.state, "broker"):
        app_instance.state.broker = EventBroker()
    if not hasattr(app_instance.state, "webhooks"):
        app_instance.state.webhooks = WebhookDispatcher(SessionLocal)

    session_factory = getattr(app_instance.state, "session_factory", SessionLocal)
    with session_factory() as db:
        is_setup_required(db, cfg)
        await sync_seats_from_registry(db, registry)

    try:
        async with ensure_fresh_session_manager().run():
            yield
    finally:
        app_instance.state.broker.close()
        await registry.close()
        await app_instance.state.webhooks.close()


app = FastAPI(title="reWORK", version=__version__, lifespan=lifespan)
app.state.settings = settings
app.state.broker = EventBroker()
app.state.webhooks = WebhookDispatcher(SessionLocal)

if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

attach_mcp(app)


# --- Health & Auth ---

@app.get("/api/health")
def health(
    registry: RuntimeRegistry = Depends(get_registry),
    cfg: Settings = Depends(get_settings),
) -> dict[str, Any]:
    kinds = registry.kinds()
    return {
        "status": "ok",
        "app": "reWORK",
        "version": __version__,
        "auth_mode": cfg.auth_mode,
        "runtime": kinds[0] if kinds else "none",
        "runtimes": kinds,
    }


@app.get("/api/auth/status", response_model=AuthStatusOut)
def auth_status(
    request: Request,
    db: Session = Depends(get_db),
    cfg: Settings = Depends(get_settings),
) -> AuthStatusOut:
    setup_needed = is_setup_required(db, cfg)
    try:
        actor = resolve_request_actor(request, db, cfg, allow_unauthenticated=True)
    except HTTPException:
        actor = None
    return AuthStatusOut(
        auth_mode=cfg.auth_mode,
        setup_required=setup_needed,
        authenticated=actor is not None and actor.kind == "human",
        owner_name=get_owner_name(db, cfg),
        principal=actor.principal if actor else None,
        mcp_url_hint=_mcp_url_hint(request, cfg),
    )


@app.post("/api/auth/setup", response_model=AuthStatusOut)
def complete_setup(
    payload: SetupIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    cfg: Settings = Depends(get_settings),
    broker: EventBroker = Depends(get_broker),
) -> AuthStatusOut:
    if not is_setup_required(db, cfg):
        raise HTTPException(status_code=409, detail="Instance is already initialized")
    if cfg.auth_mode == "password" and not payload.password:
        raise HTTPException(status_code=400, detail="Password (min 8 chars) is required in password auth mode")
    if cfg.auth_mode == "proxy":
        # Verify caller arrived via trusted proxy before completing setup.
        resolve_request_actor(request, db, cfg)

    ensure_owner_seat(db, name=payload.owner_name.strip(), cfg=cfg)
    if payload.password:
        set_setting(db, "password_hash", hash_password(payload.password), commit=False)
    set_setting(db, "setup_completed", "true", commit=False)

    if payload.workspace_name and payload.workspace_key:
        wkey = payload.workspace_key.strip().upper()
        if not db.query(Workspace).filter(Workspace.key == wkey).first():
            db.add(
                Workspace(
                    id=wkey.lower(),
                    name=payload.workspace_name.strip(),
                    key=wkey,
                    color="#3b82f6",
                )
            )
    db.commit()

    if cfg.auth_mode == "password":
        set_session_cookie(response, db, "owner", cfg)
    broker.publish("board.sync", {"reason": "setup"})
    return AuthStatusOut(
        auth_mode=cfg.auth_mode,
        setup_required=False,
        authenticated=True,
        owner_name=get_owner_name(db, cfg),
        principal="owner",
        mcp_url_hint=_mcp_url_hint(request, cfg),
    )


@app.post("/api/auth/login", response_model=AuthStatusOut)
def login(
    payload: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    cfg: Settings = Depends(get_settings),
) -> AuthStatusOut:
    if cfg.auth_mode != "password":
        raise HTTPException(status_code=400, detail=f"Password login is disabled in auth_mode='{cfg.auth_mode}'")
    stored_hash = get_setting(db, "password_hash")
    if not stored_hash or not verify_password(payload.password, stored_hash):
        raise HTTPException(status_code=401, detail="Invalid password")
    set_session_cookie(response, db, "owner", cfg)
    return AuthStatusOut(
        auth_mode=cfg.auth_mode,
        setup_required=False,
        authenticated=True,
        owner_name=get_owner_name(db, cfg),
        principal="owner",
        mcp_url_hint=_mcp_url_hint(request, cfg),
    )


@app.post("/api/auth/logout")
def logout(
    response: Response,
    cfg: Settings = Depends(get_settings),
) -> dict[str, bool]:
    clear_session_cookie(response, cfg)
    return {"ok": True}


@app.post("/api/auth/password")
def change_password(
    payload: PasswordChangeIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, bool]:
    require_human(actor)
    existing = get_setting(db, "password_hash")
    if existing and (not payload.current_password or not verify_password(payload.current_password, existing)):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    set_setting(db, "password_hash", hash_password(payload.new_password))
    return {"ok": True}


@app.patch("/api/settings")
def update_settings(
    payload: SettingsUpdateIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    cfg: Settings = Depends(get_settings),
) -> dict[str, Any]:
    require_human(actor)
    if payload.owner_name is not None:
        ensure_owner_seat(db, name=payload.owner_name.strip(), cfg=cfg)
        broker.publish("agent.changed", {"reason": "owner_renamed"})
    return {"owner_name": get_owner_name(db, cfg)}


@app.get("/api/operator-keys", response_model=list[OperatorKeyOut])
def list_operator_keys(
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[OperatorKeyOut]:
    require_human(actor)
    rows = db.query(OperatorKey).order_by(OperatorKey.created_at.desc()).all()
    return [
        OperatorKeyOut(
            id=r.id,
            name=r.name,
            key_prefix=r.key_prefix,
            created_at=r.created_at,
            last_used_at=r.last_used_at,
            revoked_at=r.revoked_at,
        )
        for r in rows
    ]


@app.post("/api/operator-keys", response_model=OperatorKeyMintOut, status_code=201)
def create_operator_key(
    payload: OperatorKeyCreateIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> OperatorKeyMintOut:
    require_human(actor)
    key, raw = mint_operator_key(db, payload.name)
    return OperatorKeyMintOut(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
        revoked_at=key.revoked_at,
        token=raw,
    )


@app.delete("/api/operator-keys/{key_id}")
def revoke_operator_key(
    key_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, bool]:
    require_human(actor)
    key = db.get(OperatorKey, key_id)
    if not key:
        raise HTTPException(status_code=404, detail="Operator key not found")
    key.revoked_at = utcnow()
    db.commit()
    return {"ok": True}


@app.get("/api/runtimes", response_model=list[RuntimeInfoOut])
async def list_runtimes(
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> list[RuntimeInfoOut]:
    return await registry.describe_runtimes()


@app.get("/api/events/stream")
async def event_stream(
    broker: EventBroker = Depends(get_broker),
    actor: Actor = Depends(get_actor),
) -> StreamingResponse:
    require_human(actor)
    return StreamingResponse(
        broker.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/whoami")
def whoami(
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    if actor.kind == "human":
        return {"kind": "human", "seat_id": None, "principal": actor.principal, "manageable_seats": "*"}
    assert actor.seat is not None
    seat = actor.seat
    return {
        "kind": "agent",
        "seat_id": seat.id,
        "slug": seat.slug,
        "name": seat.name,
        "role": seat.role,
        "paused": seat.paused,
        "reports_to": seat.reports_to_id,
        "can_manage_epics": seat.can_manage_epics,
        "can_raise_gates": seat.can_raise_gates,
        "allowed_workspaces": seat_allowed_workspaces(seat),
        "manageable_seats": sorted(manageable_seat_ids(db, seat)),
    }


# --- Workspaces ---

@app.get("/api/workspaces", response_model=list[WorkspaceOut])
def list_workspaces(
    include_archived: bool = False,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[WorkspaceOut]:
    q = db.query(Workspace)
    if not include_archived:
        q = q.filter(Workspace.archived.is_(False))
    allowed_ws = actor_allowed_workspaces(actor)
    if allowed_ws is not None:
        q = q.filter(Workspace.id.in_(allowed_ws))
    rows = q.order_by(Workspace.created_at.asc()).all()
    return [WorkspaceOut(id=r.id, name=r.name, key=r.key, color=r.color, archived=r.archived) for r in rows]


@app.post("/api/workspaces", response_model=WorkspaceOut, status_code=201)
def create_workspace(
    payload: WorkspaceCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> WorkspaceOut:
    require_human(actor)
    wkey = payload.key.strip().upper()
    if db.query(Workspace).filter(Workspace.key == wkey).first():
        raise HTTPException(status_code=409, detail="Workspace key already exists")
    ws_id = wkey.lower()
    if db.get(Workspace, ws_id):
        ws_id = f"{ws_id}-{utcnow().strftime('%H%M%S')}"
    ws = Workspace(id=ws_id, name=payload.name.strip(), key=wkey, color=payload.color)
    db.add(ws)
    db.commit()
    db.refresh(ws)
    broker.publish("workspace.changed", {"workspace_id": ws.id})
    return WorkspaceOut(id=ws.id, name=ws.name, key=ws.key, color=ws.color, archived=ws.archived)


@app.patch("/api/workspaces/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    workspace_id: str,
    payload: WorkspaceUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> WorkspaceOut:
    require_human(actor)
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        if k == "name" and isinstance(v, str):
            v = v.strip()
        setattr(ws, k, v)
    db.commit()
    db.refresh(ws)
    broker.publish("workspace.changed", {"workspace_id": ws.id})
    return WorkspaceOut(id=ws.id, name=ws.name, key=ws.key, color=ws.color, archived=ws.archived)


# --- Goals & Epics ---

@app.get("/api/goals", response_model=list[GoalOut])
def list_goals(
    workspace_id: str | None = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[GoalOut]:
    q = db.query(Goal)
    allowed_ws = actor_allowed_workspaces(actor)
    if allowed_ws is not None:
        q = q.filter(Goal.workspace_id.in_(allowed_ws))
    if workspace_id and workspace_id != "all":
        assert_can_access_workspace(actor, workspace_id)
        q = q.filter(Goal.workspace_id == workspace_id)
    rows = q.order_by(Goal.created_at.asc()).all()
    return [GoalOut(id=r.id, workspace_id=r.workspace_id, title=r.title, target=r.target) for r in rows]


@app.post("/api/goals", response_model=GoalOut, status_code=201)
def create_goal(
    payload: GoalCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> GoalOut:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    if not db.get(Workspace, payload.workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    goal = Goal(workspace_id=payload.workspace_id, title=payload.title.strip(), target=payload.target.strip())
    db.add(goal)
    db.commit()
    db.refresh(goal)
    broker.publish("goal.changed", {"goal_id": goal.id})
    return GoalOut(id=goal.id, workspace_id=goal.workspace_id, title=goal.title, target=goal.target)


@app.patch("/api/goals/{goal_id}", response_model=GoalOut)
def update_goal(
    goal_id: str,
    payload: GoalUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> GoalOut:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    goal = db.get(Goal, goal_id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(goal, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    db.refresh(goal)
    broker.publish("goal.changed", {"goal_id": goal.id})
    return GoalOut(id=goal.id, workspace_id=goal.workspace_id, title=goal.title, target=goal.target)


@app.delete("/api/goals/{goal_id}")
def delete_goal(
    goal_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    goal = db.get(Goal, goal_id)
    if not goal:
        raise HTTPException(status_code=404, detail="Goal not found")
    db.delete(goal)
    db.commit()
    broker.publish("goal.changed", {"goal_id": goal_id})
    return {"ok": True}


@app.get("/api/epics", response_model=list[EpicOut])
def list_epics(
    workspace_id: str | None = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[EpicOut]:
    q = db.query(Epic)
    allowed_ws = actor_allowed_workspaces(actor)
    if allowed_ws is not None:
        q = q.filter(Epic.workspace_id.in_(allowed_ws))
    if workspace_id and workspace_id != "all":
        assert_can_access_workspace(actor, workspace_id)
        q = q.filter(Epic.workspace_id == workspace_id)
    rows = q.order_by(Epic.created_at.asc()).all()
    return [
        EpicOut(
            id=r.id,
            workspace_id=r.workspace_id,
            goal_id=r.goal_id,
            key=r.key,
            name=r.name,
            color=r.color,
            owner_agent_id=r.owner_agent_id,
        )
        for r in rows
    ]


@app.post("/api/epics", response_model=EpicOut, status_code=201)
def create_epic(
    payload: EpicCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> EpicOut:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    owner = resolve_seat(db, payload.owner_agent_id) if payload.owner_agent_id else None
    if payload.owner_agent_id and not owner:
        raise HTTPException(status_code=404, detail="Owner agent seat not found")
    try:
        _, epic_key = next_workspace_key(db, payload.workspace_id, kind="epic")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    epic = Epic(
        workspace_id=payload.workspace_id,
        goal_id=payload.goal_id,
        key=epic_key,
        name=payload.name.strip(),
        color=payload.color,
        owner_agent_id=owner.id if owner else None,
    )
    db.add(epic)
    db.commit()
    db.refresh(epic)
    broker.publish("epic.changed", {"epic_id": epic.id})
    return EpicOut(
        id=epic.id,
        workspace_id=epic.workspace_id,
        goal_id=epic.goal_id,
        key=epic.key,
        name=epic.name,
        color=epic.color,
        owner_agent_id=epic.owner_agent_id,
    )


@app.patch("/api/epics/{epic_id}", response_model=EpicOut)
def update_epic(
    epic_id: str,
    payload: EpicUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> EpicOut:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    epic = db.get(Epic, epic_id)
    if not epic:
        raise HTTPException(status_code=404, detail="Epic not found")
    data = payload.model_dump(exclude_unset=True)
    if "owner_agent_id" in data and data["owner_agent_id"] is not None:
        owner = resolve_seat(db, data["owner_agent_id"])
        if not owner:
            raise HTTPException(status_code=404, detail="Owner agent seat not found")
        data["owner_agent_id"] = owner.id
    for k, v in data.items():
        setattr(epic, k, v.strip() if isinstance(v, str) and k == "name" else v)
    db.commit()
    db.refresh(epic)
    broker.publish("epic.changed", {"epic_id": epic.id})
    return EpicOut(
        id=epic.id,
        workspace_id=epic.workspace_id,
        goal_id=epic.goal_id,
        key=epic.key,
        name=epic.name,
        color=epic.color,
        owner_agent_id=epic.owner_agent_id,
    )


@app.delete("/api/epics/{epic_id}")
def delete_epic(
    epic_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    assert_not_paused(actor)
    assert_can_manage_epics(actor)
    epic = db.get(Epic, epic_id)
    if not epic:
        raise HTTPException(status_code=404, detail="Epic not found")
    db.delete(epic)
    db.commit()
    broker.publish("epic.changed", {"epic_id": epic_id})
    return {"ok": True}


# --- Issues ---

@app.get("/api/issues", response_model=list[IssueOut])
def list_issues(
    workspace_id: str | None = None,
    status: str | None = None,
    assignee_agent_id: str | None = None,
    epic_id: str | None = None,
    include_details: bool = False,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[IssueOut]:
    q = db.query(Issue)
    allowed_ws = actor_allowed_workspaces(actor)
    if allowed_ws is not None:
        q = q.filter(Issue.workspace_id.in_(allowed_ws))
    if workspace_id and workspace_id != "all":
        assert_can_access_workspace(actor, workspace_id)
        q = q.filter(Issue.workspace_id == workspace_id)
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        q = q.filter(Issue.status.in_(statuses))
    if assignee_agent_id and assignee_agent_id != "all":
        seat = resolve_seat(db, assignee_agent_id)
        q = q.filter(Issue.assignee_agent_id == (seat.id if seat else assignee_agent_id))
    if epic_id:
        q = q.filter(Issue.epic_id == epic_id)
    allowed_read = readable_seat_ids(db, actor)
    if allowed_read is not None:
        q = q.filter(Issue.assignee_agent_id.in_(allowed_read))
    rows = q.order_by(Issue.updated_at.desc()).all()
    return serialize_issues(db, rows, include_details=include_details)


@app.post("/api/issues", response_model=IssueOut, status_code=201)
def post_issue(
    payload: IssueCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> IssueOut:
    assert_not_paused(actor)
    assert_can_access_workspace(actor, payload.workspace_id)
    target_seat_id: str | None = None
    if payload.assignee_agent_id:
        seat = resolve_seat(db, payload.assignee_agent_id)
        if not seat:
            raise HTTPException(status_code=404, detail="Assignee agent seat not found")
        target_seat_id = seat.id
    elif actor.kind == "agent" and actor.seat and actor_allowed_workspaces(actor) is None:
        target_seat_id = actor.seat.id

    assert_can_manage_seat(db, actor, target_seat_id)
    payload_clean = payload.model_copy(update={"assignee_agent_id": target_seat_id})
    try:
        issue = create_issue(db, payload_clean)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    out = serialize_issue(db, issue, include_details=True)
    broker.publish("issue.changed", {"issue_id": issue.id, "key": issue.key})
    webhooks.dispatch_background(
        "issue.assigned" if issue.assignee_agent_id else "issue.created",
        {"issue_id": issue.id, "issue_key": issue.key, "title": issue.title, "assignee_agent_id": issue.assignee_agent_id},
        agent_id=issue.assignee_agent_id,
    )
    return out


@app.get("/api/issues/{issue_ref}", response_model=IssueOut)
def get_issue(
    issue_ref: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> IssueOut:
    issue = find_issue(db, issue_ref, with_details=True)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    assert_can_read_issue(db, actor, issue)
    return serialize_issue(db, issue, include_details=True)


class IssueUpdateResult(BaseModel):
    issue: IssueOut
    unblocked_keys: list[str]


@app.patch("/api/issues/{issue_ref}", response_model=IssueUpdateResult)
def patch_issue(
    issue_ref: str,
    payload: IssueUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> IssueUpdateResult:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref, with_details=True)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    prev_assignee = issue.assignee_agent_id
    prev_status = issue.status
    new_assignee_id: str | None = None
    fields_set = payload.model_fields_set
    if "assignee_agent_id" in fields_set and payload.assignee_agent_id is not None:
        seat = resolve_seat(db, payload.assignee_agent_id)
        if not seat:
            raise HTTPException(status_code=404, detail="Assignee agent seat not found")
        new_assignee_id = seat.id
        payload = payload.model_copy(update={"assignee_agent_id": seat.id})

    assert_can_manage_issue(db, actor, issue, new_assignee_id=new_assignee_id)
    updated, unblocked = update_issue(db, issue, payload)
    out = serialize_issue(db, updated, include_details=True)
    broker.publish("issue.changed", {"issue_id": updated.id, "key": updated.key})

    if updated.assignee_agent_id and updated.assignee_agent_id != prev_assignee:
        webhooks.dispatch_background(
            "issue.assigned",
            {"issue_id": updated.id, "issue_key": updated.key, "title": updated.title, "assignee_agent_id": updated.assignee_agent_id},
            agent_id=updated.assignee_agent_id,
        )
    elif updated.assignee_agent_id and updated.status == "in_progress" and prev_status != "in_progress":
        webhooks.dispatch_background(
            "issue.started",
            {"issue_id": updated.id, "issue_key": updated.key, "title": updated.title, "assignee_agent_id": updated.assignee_agent_id},
            agent_id=updated.assignee_agent_id,
        )
    else:
        webhooks.dispatch_background(
            "issue.updated",
            {"issue_id": updated.id, "issue_key": updated.key, "status": updated.status},
            agent_id=updated.assignee_agent_id,
        )

    for u in unblocked:
        webhooks.dispatch_background(
            "issue.unblocked",
            {"issue_id": u.id, "issue_key": u.key, "unblocked_by": updated.key},
            agent_id=u.assignee_agent_id,
        )

    return IssueUpdateResult(issue=out, unblocked_keys=[u.key for u in unblocked])


@app.delete("/api/issues/{issue_ref}")
def delete_issue(
    issue_ref: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    assert_can_manage_issue(db, actor, issue)
    iid = issue.id
    db.delete(issue)
    db.commit()
    broker.publish("issue.changed", {"issue_id": iid, "deleted": True})
    return {"ok": True}


@app.post("/api/issues/{issue_ref}/checkout", response_model=IssueOut)
def checkout_issue(
    issue_ref: str,
    payload: IssueCheckout,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> IssueOut:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref, with_details=True)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    seat_ref = payload.agent_id or actor.agent_id
    seat = resolve_seat(db, seat_ref)
    if not seat:
        raise HTTPException(status_code=400, detail="A valid agent seat is required for checkout")

    assert_can_manage_issue(db, actor, issue, new_assignee_id=seat.id)
    open_blockers = has_unresolved_blockers(db, issue.id)
    if open_blockers:
        raise HTTPException(status_code=422, detail=f"Blocked by unresolved issues: {', '.join(open_blockers)}")
    if issue.checked_out_by and issue.checked_out_by != seat.id:
        raise HTTPException(status_code=409, detail=f"Already checked out by {issue.checked_out_by}")

    issue.checked_out_by = seat.id
    issue.checked_out_at = utcnow()
    issue.assignee_agent_id = seat.id
    if issue.status in ("backlog", "todo", "blocked"):
        issue.status = "in_progress"
    issue.updated_at = utcnow()
    db.commit()
    db.refresh(issue)
    broker.publish("issue.changed", {"issue_id": issue.id, "key": issue.key})
    return serialize_issue(db, issue, include_details=True)


@app.post("/api/issues/{issue_ref}/release", response_model=IssueOut)
def release_issue(
    issue_ref: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> IssueOut:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref, with_details=True)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    assert_can_manage_issue(db, actor, issue)
    issue.checked_out_by = None
    issue.checked_out_at = None
    db.commit()
    db.refresh(issue)
    broker.publish("issue.changed", {"issue_id": issue.id, "key": issue.key})
    return serialize_issue(db, issue, include_details=True)


# --- Durable Issue Comments ---

@app.post("/api/issues/{issue_ref}/comments", response_model=IssueCommentOut, status_code=201)
def post_issue_comment(
    issue_ref: str,
    payload: IssueCommentCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> IssueCommentOut:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    assert_can_manage_issue(db, actor, issue)
    comment = add_comment(
        db,
        issue,
        payload.body,
        author_type="agent" if actor.kind == "agent" else "user",
        author_agent_id=actor.agent_id,
        commit=False,
    )
    if actor.kind == "human" and issue.assignee_agent_id:
        enqueue_agent_event(
            db,
            agent_id=issue.assignee_agent_id,
            event_type="issue.commented",
            issue_id=issue.id,
            payload={"issue_key": issue.key, "body": comment.body, "author_type": "user"},
        )
    db.commit()
    db.refresh(comment)
    broker.publish("comment.created", {"issue_id": issue.id, "comment_id": comment.id})
    if actor.kind == "human" and issue.assignee_agent_id:
        webhooks.dispatch_background(
            "issue.commented",
            {"issue_id": issue.id, "issue_key": issue.key, "body": comment.body, "assignee_agent_id": issue.assignee_agent_id},
            agent_id=issue.assignee_agent_id,
        )
    return IssueCommentOut(
        id=comment.id,
        author_type=comment.author_type,  # type: ignore[arg-type]
        author_agent_id=comment.author_agent_id,
        body=comment.body,
        created_at=comment.created_at,
    )


# --- Subissues ---

@app.post("/api/issues/{issue_ref}/subissues", response_model=SubissueOut, status_code=201)
def add_subissue(
    issue_ref: str,
    payload: SubissueCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> SubissueOut:
    assert_not_paused(actor)
    issue = find_issue(db, issue_ref, with_details=True)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    assert_can_manage_issue(db, actor, issue)
    pos = len(issue.subissues)
    sub = Subissue(issue_id=issue.id, title=payload.title.strip(), position=pos)
    issue.updated_at = utcnow()
    db.add(sub)
    db.commit()
    db.refresh(sub)
    broker.publish("issue.changed", {"issue_id": issue.id, "key": issue.key})
    return SubissueOut(id=sub.id, title=sub.title, done=sub.done, position=sub.position)


@app.patch("/api/subissues/{subissue_id}", response_model=SubissueOut)
def patch_subissue(
    subissue_id: str,
    payload: SubissueUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> SubissueOut:
    assert_not_paused(actor)
    sub = db.get(Subissue, subissue_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Subissue not found")
    if sub.issue:
        assert_can_manage_issue(db, actor, sub.issue)
    if payload.title is not None:
        sub.title = payload.title.strip()
    if payload.done is not None:
        sub.done = payload.done
    if sub.issue:
        sub.issue.updated_at = utcnow()
    db.commit()
    db.refresh(sub)
    broker.publish("issue.changed", {"issue_id": sub.issue_id})
    return SubissueOut(id=sub.id, title=sub.title, done=sub.done, position=sub.position)


@app.delete("/api/subissues/{subissue_id}")
def delete_subissue(
    subissue_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    assert_not_paused(actor)
    sub = db.get(Subissue, subissue_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Subissue not found")
    if sub.issue:
        assert_can_manage_issue(db, actor, sub.issue)
    iid = sub.issue_id
    db.delete(sub)
    db.commit()
    broker.publish("issue.changed", {"issue_id": iid})
    return {"ok": True}


# --- Agent Seats, Heartbeat, Event Queue, Tokens & Runtime Pass-Through ---

@app.get("/api/agents", response_model=list[AgentOut])
async def list_agents(
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> list[AgentOut]:
    return await serialize_agents(db, registry)


@app.post("/api/agents/sync")
async def sync_agents(
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, int]:
    require_human(actor)
    count = await sync_seats_from_registry(db, registry)
    broker.publish("agent.changed", {"synced": count})
    return {"synced": count}


@app.post("/api/agents/me/heartbeat")
def agent_heartbeat(
    payload: HeartbeatIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, Any]:
    seat = require_agent(actor)
    record_heartbeat(db, seat, state=payload.state, model=payload.model)
    broker.publish("agent.changed", {"agent_id": seat.id, "state": payload.state})
    return {
        "ok": True,
        "seat_id": seat.id,
        "state": seat.reported_state,
        "model": seat.reported_model,
        "last_seen_at": seat.last_seen_at,
    }


@app.get("/api/agents/me/events", response_model=list[AgentEventOut])
def list_my_events(
    unread_only: bool = True,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[AgentEventOut]:
    seat = require_agent(actor)
    q = db.query(AgentEvent).filter(AgentEvent.agent_id == seat.id)
    if unread_only:
        q = q.filter(AgentEvent.acked_at.is_(None))
    rows = q.order_by(AgentEvent.created_at.asc()).limit(limit).all()
    return [
        AgentEventOut(
            id=r.id,
            agent_id=r.agent_id,
            event_type=r.event_type,
            issue_id=r.issue_id,
            gate_id=r.gate_id,
            payload=json.loads(r.payload_json or "{}"),
            created_at=r.created_at,
            acked_at=r.acked_at,
        )
        for r in rows
    ]


@app.post("/api/agents/me/events/ack")
def ack_my_events(
    payload: AckEventsIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, int]:
    seat = require_agent(actor)
    now = utcnow()
    rows = (
        db.query(AgentEvent)
        .filter(AgentEvent.agent_id == seat.id, AgentEvent.id.in_(payload.event_ids), AgentEvent.acked_at.is_(None))
        .all()
    )
    for r in rows:
        r.acked_at = now
    db.commit()
    return {"acked": len(rows)}


@app.post("/api/agents", response_model=AgentOut, status_code=201)
async def create_agent_seat(
    payload: AgentCreate,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> AgentOut:
    require_human(actor)
    slug = payload.slug or slugify(payload.name)
    if db.query(AgentSeat).filter(AgentSeat.slug == slug).first():
        raise HTTPException(status_code=409, detail="Agent slug already exists")
    mgr_id: str | None = None
    if payload.reports_to:
        mgr = resolve_seat(db, payload.reports_to)
        if not mgr:
            raise HTTPException(status_code=404, detail="Manager seat not found")
        mgr_id = mgr.id
    seat = AgentSeat(
        id=slug,
        slug=slug,
        name=payload.name.strip(),
        role=payload.role.strip(),
        description=payload.description.strip(),
        color=payload.color,
        reports_to_id=mgr_id,
        can_raise_gates=payload.can_raise_gates,
        can_manage_epics=payload.can_manage_epics,
        allowed_workspaces_json=encode_allowed_workspaces(payload.allowed_workspaces),
        runtime_kind=payload.runtime,
        external_agent_id=payload.external_agent_id,
    )
    db.add(seat)
    db.commit()
    broker.publish("agent.changed", {"agent_id": seat.id})
    for a in await serialize_agents(db, registry):
        if a.id == seat.id:
            return a
    raise HTTPException(status_code=500, detail="Created seat not returned")


@app.patch("/api/agents/{agent_ref}", response_model=AgentOut)
async def update_agent_seat(
    agent_ref: str,
    payload: AgentUpdate,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> AgentOut:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat:
        raise HTTPException(status_code=404, detail="Agent seat not found")

    data = payload.model_dump(exclude_unset=True)
    if "reports_to" in data:
        mgr_ref = data.pop("reports_to")
        mgr = resolve_seat(db, mgr_ref) if mgr_ref else None
        if mgr_ref and not mgr:
            raise HTTPException(status_code=404, detail="Manager seat not found")
        assert_no_hierarchy_cycle(db, seat.id, mgr.id if mgr else None)
        seat.reports_to_id = mgr.id if mgr else None
    if "runtime" in data:
        seat.runtime_kind = data.pop("runtime") or "none"
    if "allowed_workspaces" in data:
        seat.allowed_workspaces_json = encode_allowed_workspaces(data.pop("allowed_workspaces"))
    for field, value in data.items():
        if field in ("name", "role", "description") and isinstance(value, str):
            value = value.strip()
        setattr(seat, field, value)
    seat.updated_at = utcnow()
    db.commit()
    broker.publish("agent.changed", {"agent_id": seat.id})

    for a in await serialize_agents(db, registry):
        if a.id == seat.id:
            return a
    if seat.archived:
        return AgentOut(
            id=seat.id,
            slug=seat.slug,
            name=seat.name,
            role=seat.role,
            description=seat.description,
            runtime=seat.runtime_kind,
            external_agent_id=seat.external_agent_id,
            model="archived",
            state="offline",
            paused=seat.paused,
        )
    raise HTTPException(status_code=404, detail="Agent seat not found")


@app.post("/api/agents/{agent_ref}/token", response_model=TokenMintOut)
def create_agent_token(
    agent_ref: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> TokenMintOut:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat:
        raise HTTPException(status_code=404, detail="Agent seat not found")
    token = mint_seat_token(db, seat)
    broker.publish("agent.changed", {"agent_id": seat.id})
    return TokenMintOut(agent_id=seat.id, token=token)


@app.delete("/api/agents/{agent_ref}/token")
def delete_agent_token(
    agent_ref: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat:
        raise HTTPException(status_code=404, detail="Agent seat not found")
    revoke_seat_token(db, seat)
    broker.publish("agent.changed", {"agent_id": seat.id})
    return {"ok": True}


@app.get("/api/agents/{agent_ref}/avatar")
async def get_agent_avatar(
    agent_ref: str,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> Response:
    seat = resolve_seat(db, agent_ref)
    if not seat or not seat.external_agent_id:
        raise HTTPException(status_code=404, detail="Avatar not found")
    adapter = registry.get(seat.runtime_kind)
    blob = await adapter.get_avatar(seat.external_agent_id)
    if not blob:
        raise HTTPException(status_code=404, detail="Avatar not found")
    return Response(
        content=blob.content,
        media_type=blob.content_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@app.get("/api/agents/{agent_ref}/thread", response_model=ThreadViewOut)
async def get_agent_thread(
    agent_ref: str,
    thread_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> ThreadViewOut:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat:
        raise HTTPException(status_code=404, detail="Agent seat not found")
    adapter = registry.get(seat.runtime_kind)
    if not seat.external_agent_id or not adapter.capabilities.live_chat:
        return ThreadViewOut(
            runtime=seat.runtime_kind,
            agent_id=seat.id,
            thread_id=None,
            busy=False,
            capabilities=adapter.capabilities,
            messages=[],
        )
    tid, busy, messages, ext_url = await adapter.get_thread(seat.external_agent_id, thread_id)
    return ThreadViewOut(
        runtime=adapter.kind,
        agent_id=seat.id,
        thread_id=tid,
        busy=busy,
        capabilities=adapter.capabilities,
        external_url=ext_url,
        messages=messages,
    )


@app.post("/api/agents/{agent_ref}/messages")
async def send_agent_message(
    agent_ref: str,
    payload: SendMessageIn,
    thread_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> dict[str, Any]:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat:
        raise HTTPException(status_code=404, detail="Agent seat not found")
    text = payload.text.strip()
    adapter = registry.get(seat.runtime_kind)
    if not seat.external_agent_id or not adapter.capabilities.live_chat:
        # Universal fallback: queue direct message into MCP event inbox + webhook.
        ev = enqueue_agent_event(
            db,
            agent_id=seat.id,
            event_type="direct.message",
            payload={"text": text},
            commit=True,
        )
        webhooks.dispatch_background(
            "direct.message",
            {"agent_id": seat.id, "text": text, "event_id": ev.id if ev else None},
            agent_id=seat.id,
        )
        broker.publish("thread.updated", {"agent_id": seat.id})
        return {"ok": True, "queued": True, "event_id": ev.id if ev else None}

    tid, _, _, _ = await adapter.get_thread(seat.external_agent_id, thread_id)
    if not tid:
        tid = await adapter.create_thread(seat.external_agent_id, "Direct chat")
    try:
        res = await adapter.send_message(seat.external_agent_id, tid, text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Runtime send failed: {exc}") from exc
    broker.publish("thread.updated", {"agent_id": seat.id, "thread_id": tid})
    return {"ok": True, "thread_id": tid, "runtime_response": res}


@app.post("/api/agents/{agent_ref}/stop")
async def stop_agent_run(
    agent_ref: str,
    thread_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> dict[str, bool]:
    require_human(actor)
    seat = resolve_seat(db, agent_ref)
    if not seat or not seat.external_agent_id:
        return {"ok": False}
    adapter = registry.get(seat.runtime_kind)
    if not adapter.capabilities.stop_run:
        return {"ok": False}
    tid, _, _, _ = await adapter.get_thread(seat.external_agent_id, thread_id)
    if not tid:
        return {"ok": False}
    return {"ok": await adapter.stop_run(seat.external_agent_id, tid)}


@app.get("/api/issues/{issue_ref}/thread", response_model=ThreadViewOut)
async def get_issue_thread(
    issue_ref: str,
    thread_record_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> ThreadViewOut:
    require_human(actor)
    issue = find_issue(db, issue_ref)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    binding: IssueThread | None = None
    if thread_record_id:
        binding = (
            db.query(IssueThread)
            .filter(IssueThread.id == thread_record_id, IssueThread.issue_id == issue.id)
            .first()
        )
    else:
        binding = get_active_thread_binding(db, issue)

    if binding:
        adapter = registry.get(binding.runtime_kind)
        if not adapter.capabilities.live_chat:
            return ThreadViewOut(
                runtime=adapter.kind,
                agent_id=binding.agent_id,
                thread_id=binding.external_thread_id,
                busy=False,
                capabilities=adapter.capabilities,
                messages=[],
            )
        tid, busy, messages, ext_url = await adapter.get_thread(binding.external_agent_id, binding.external_thread_id)
        return ThreadViewOut(
            runtime=adapter.kind,
            agent_id=binding.agent_id,
            thread_id=tid,
            busy=busy,
            capabilities=adapter.capabilities,
            external_url=ext_url,
            messages=messages,
        )

    if not issue.assignee_agent_id:
        return ThreadViewOut(
            runtime="none",
            agent_id="",
            thread_id=None,
            busy=False,
            capabilities=RuntimeCapabilitiesOut(),
            messages=[],
        )
    seat = db.get(AgentSeat, issue.assignee_agent_id)
    adapter = registry.get(seat.runtime_kind if seat else "none")
    return ThreadViewOut(
        runtime=adapter.kind,
        agent_id=issue.assignee_agent_id,
        thread_id=None,
        busy=False,
        capabilities=adapter.capabilities,
        messages=[],
    )


@app.post("/api/issues/{issue_ref}/thread/messages")
async def send_issue_thread_message(
    issue_ref: str,
    payload: SendMessageIn,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, Any]:
    require_human(actor)
    issue = find_issue(db, issue_ref)
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    if not issue.assignee_agent_id:
        raise HTTPException(status_code=400, detail="Assign an agent seat before messaging on this issue")
    seat = db.get(AgentSeat, issue.assignee_agent_id)
    if not seat or not seat.external_agent_id:
        raise HTTPException(status_code=400, detail="Assigned seat has no live runtime bound")
    adapter = registry.get(seat.runtime_kind)
    if not adapter.capabilities.live_chat:
        raise HTTPException(status_code=400, detail=f"Runtime '{seat.runtime_kind}' does not support live chat")

    binding = get_active_thread_binding(db, issue)
    is_new = False
    if not binding:
        try:
            ext_tid = await adapter.create_thread(seat.external_agent_id, f"{issue.key}: {issue.title}")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not create runtime thread: {exc}") from exc
        # Commit thread binding immediately so a subsequent send failure never orphans the runtime thread.
        binding = IssueThread(
            issue_id=issue.id,
            agent_id=seat.id,
            runtime_kind=seat.runtime_kind,
            external_agent_id=seat.external_agent_id,
            external_thread_id=ext_tid,
            status="pending",
        )
        db.add(binding)
        db.commit()
        db.refresh(binding)
        is_new = True

    text = payload.text.strip()
    if is_new and issue.description:
        outbound = f"[{issue.key}] {issue.title}\n\n{issue.description}\n\n{text}"
    elif is_new:
        outbound = f"[{issue.key}] {issue.title}\n\n{text}"
    else:
        outbound = text

    try:
        res = await adapter.send_message(seat.external_agent_id, binding.external_thread_id, outbound)
    except Exception as exc:
        binding.status = "send_failed"
        db.commit()
        raise HTTPException(status_code=502, detail=f"Runtime send failed: {exc}") from exc

    binding.status = "active"
    issue.updated_at = utcnow()
    db.commit()
    broker.publish("thread.updated", {"issue_id": issue.id, "thread_id": binding.external_thread_id})
    return {"ok": True, "thread_id": binding.external_thread_id, "runtime_response": res}


@app.post("/api/issues/{issue_ref}/thread/stop")
async def stop_issue_thread(
    issue_ref: str,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> dict[str, bool]:
    require_human(actor)
    issue = find_issue(db, issue_ref)
    if not issue:
        return {"ok": False}
    binding = get_active_thread_binding(db, issue)
    if not binding:
        return {"ok": False}
    adapter = registry.get(binding.runtime_kind)
    if not adapter.capabilities.stop_run:
        return {"ok": False}
    return {"ok": await adapter.stop_run(binding.external_agent_id, binding.external_thread_id)}


# --- Unified Inbox & Explicit Gates ---

@app.get("/api/inbox", response_model=list[InboxItemOut])
async def get_inbox(
    workspace_id: str | None = None,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
) -> list[InboxItemOut]:
    require_human(actor)
    return await build_inbox(db, registry, workspace_id=workspace_id)


@app.get("/api/gates", response_model=list[GateOut])
def list_gates(
    status: str = "open",
    workspace_id: str | None = None,
    issue_ref: str | None = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[GateOut]:
    q = db.query(Gate)
    allowed_ws = actor_allowed_workspaces(actor)
    if allowed_ws is not None:
        q = q.filter(Gate.workspace_id.in_(allowed_ws))
    if status and status != "all":
        q = q.filter(Gate.status == status)
    if workspace_id and workspace_id != "all":
        assert_can_access_workspace(actor, workspace_id)
        q = q.filter(Gate.workspace_id == workspace_id)
    if issue_ref:
        iss = find_issue(db, issue_ref)
        if not iss:
            return []
        q = q.filter(Gate.issue_id == iss.id)

    allowed = readable_seat_ids(db, actor)
    if allowed is not None:
        q = q.filter(Gate.agent_id.in_(allowed))

    rows = q.order_by(Gate.created_at.desc()).all()
    return [serialize_gate(db, g) for g in rows]


@app.get("/api/gates/{gate_id}", response_model=GateOut)
def get_gate(
    gate_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> GateOut:
    gate = db.get(Gate, gate_id)
    if not gate:
        raise HTTPException(status_code=404, detail="Gate not found")
    assert_can_access_workspace(actor, gate.workspace_id)
    allowed = readable_seat_ids(db, actor)
    if allowed is not None and (gate.agent_id is None or gate.agent_id not in allowed):
        raise HTTPException(status_code=403, detail="Permission denied for this gate")
    return serialize_gate(db, gate)


@app.post("/api/gates", status_code=201)
def create_gate(
    payload: GateCreate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> dict[str, Any]:
    assert_not_paused(actor)
    assert_can_raise_gates(actor)
    assert_can_access_workspace(actor, payload.workspace_id)
    if not db.get(Workspace, payload.workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
    issue = find_issue(db, payload.issue_id) if payload.issue_id else None
    if issue:
        assert_can_manage_issue(db, actor, issue)
    seat = resolve_seat(db, payload.agent_id) if payload.agent_id else actor.seat
    gate = Gate(
        workspace_id=payload.workspace_id,
        issue_id=issue.id if issue else None,
        agent_id=seat.id if seat else (issue.assignee_agent_id if issue else None),
        kind=payload.kind,
        title=payload.title.strip(),
        body=payload.body.strip(),
        command=payload.command,
        options_json=json.dumps([o.model_dump() for o in payload.options]),
    )
    db.add(gate)
    if issue and issue.status != "done":
        issue.status = "blocked"
        issue.updated_at = utcnow()
        add_comment(
            db,
            issue,
            f"Gate raised ({payload.kind}): {payload.title}",
            author_type="agent" if actor.kind == "agent" else "system",
            author_agent_id=actor.agent_id,
            commit=False,
        )
    db.commit()
    db.refresh(gate)
    broker.publish("gate.changed", {"gate_id": gate.id, "status": gate.status})
    webhooks.dispatch_background(
        "gate.created",
        {"gate_id": gate.id, "title": gate.title, "kind": gate.kind, "issue_id": gate.issue_id},
        agent_id=gate.agent_id,
    )
    return {"id": gate.id, "status": gate.status}


@app.post("/api/gates/{gate_id}/resolve", response_model=GateResolveOut)
async def resolve_gate(
    gate_id: str,
    payload: GateResolve,
    db: Session = Depends(get_db),
    registry: RuntimeRegistry = Depends(get_registry),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> GateResolveOut:
    require_human(actor)
    gate = db.get(Gate, gate_id)
    if not gate:
        raise HTTPException(status_code=404, detail="Gate not found")
    raw_opts = json.loads(gate.options_json or "[]")
    chosen = (
        raw_opts[payload.option_index]
        if payload.option_index is not None and 0 <= payload.option_index < len(raw_opts)
        else {}
    )
    next_status = payload.next_status or chosen.get("next_status")
    reply_text = payload.reply or chosen.get("reply") or chosen.get("label")

    gate.status = "resolved"
    gate.decision_note = reply_text
    gate.resolved_at = utcnow()

    unblocked_keys: list[str] = []
    issue: Issue | None = db.get(Issue, gate.issue_id) if gate.issue_id else None
    target_agent_id = gate.agent_id or (issue.assignee_agent_id if issue else None)

    if issue:
        if reply_text:
            prefix = "Gate dismissed" if payload.silent else f"Decision ({gate.kind})"
            add_comment(db, issue, f"{prefix}: {reply_text}", author_type="user", commit=False)
        if next_status:
            _, unblocked = update_issue(db, issue, IssueUpdate(status=next_status, touch=True))
            unblocked_keys = [u.key for u in unblocked]

    # Always enqueue a durable MCP event for the owning seat unless dismissed silently.
    if target_agent_id and not payload.silent:
        enqueue_agent_event(
            db,
            agent_id=target_agent_id,
            event_type="gate.resolved",
            issue_id=issue.id if issue else None,
            gate_id=gate.id,
            payload={
                "gate_id": gate.id,
                "gate_title": gate.title,
                "issue_key": issue.key if issue else None,
                "decision": reply_text,
                "next_status": next_status,
            },
        )
    db.commit()

    delivery = RuntimeDeliveryOut(attempted=False, ok=True, error=None)
    if issue and reply_text and not payload.silent:
        binding = get_active_thread_binding(db, issue)
        if binding:
            adapter = registry.get(binding.runtime_kind)
            if adapter.capabilities.live_chat:
                delivery.attempted = True
                try:
                    await adapter.send_message(
                        binding.external_agent_id,
                        binding.external_thread_id,
                        f"[Decision on {issue.key}] {reply_text}",
                    )
                except Exception as exc:
                    delivery.ok = False
                    delivery.error = str(exc)[:300]
        elif issue.status in ("todo", "in_progress") and issue.assignee_agent_id:
            seat = db.get(AgentSeat, issue.assignee_agent_id)
            if seat and seat.external_agent_id:
                adapter = registry.get(seat.runtime_kind)
                if adapter.capabilities.live_chat:
                    delivery.attempted = True
                    try:
                        ext_tid = await adapter.create_thread(seat.external_agent_id, f"{issue.key}: {issue.title}")
                        binding = IssueThread(
                            issue_id=issue.id,
                            agent_id=seat.id,
                            runtime_kind=seat.runtime_kind,
                            external_agent_id=seat.external_agent_id,
                            external_thread_id=ext_tid,
                            status="pending",
                        )
                        db.add(binding)
                        db.commit()
                        await adapter.send_message(
                            seat.external_agent_id,
                            ext_tid,
                            f"[Decision on {issue.key}] {issue.title}\n\nGate: {gate.title}\nDecision: {reply_text}",
                        )
                        binding.status = "active"
                        db.commit()
                    except Exception as exc:
                        delivery.ok = False
                        delivery.error = str(exc)[:300]

    broker.publish("gate.changed", {"gate_id": gate.id, "status": "resolved"})
    if not payload.silent:
        webhooks.dispatch_background(
            "gate.resolved",
            {
                "gate_id": gate.id,
                "gate_title": gate.title,
                "issue_id": issue.id if issue else None,
                "issue_key": issue.key if issue else None,
                "decision": reply_text,
                "next_status": next_status,
            },
            agent_id=target_agent_id,
        )

    return GateResolveOut(ok=True, unblocked_keys=unblocked_keys, runtime_delivery=delivery)


class DismissAlertIn(BaseModel):
    alert_key: str


@app.post("/api/alerts/dismiss")
def dismiss_alert(
    payload: DismissAlertIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    broker: EventBroker = Depends(get_broker),
) -> dict[str, bool]:
    require_human(actor)
    if not db.get(DismissedAlert, payload.alert_key):
        db.add(DismissedAlert(alert_key=payload.alert_key))
        db.commit()
    broker.publish("inbox.changed", {"dismissed": payload.alert_key})
    return {"ok": True}


# --- Webhooks ---

def _serialize_webhook(w: Webhook) -> WebhookOut:
    return WebhookOut(
        id=w.id,
        name=w.name,
        url=w.url,
        agent_id=w.agent_id,
        events=json.loads(w.events_json or '["*"]'),
        enabled=w.enabled,
        created_at=w.created_at,
    )


@app.get("/api/webhooks", response_model=list[WebhookOut])
def list_webhooks(
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[WebhookOut]:
    require_human(actor)
    rows = db.query(Webhook).order_by(Webhook.created_at.desc()).all()
    return [_serialize_webhook(r) for r in rows]


@app.post("/api/webhooks", response_model=WebhookMintOut, status_code=201)
def create_webhook(
    payload: WebhookCreateIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> WebhookMintOut:
    require_human(actor)
    if not payload.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Webhook URL must start with http:// or https://")
    secret = generate_webhook_secret()
    w = Webhook(
        name=payload.name.strip(),
        url=payload.url.strip(),
        secret=secret,
        agent_id=payload.agent_id,
        events_json=json.dumps(payload.events or ["*"]),
        enabled=payload.enabled,
    )
    db.add(w)
    db.commit()
    db.refresh(w)
    base = _serialize_webhook(w)
    return WebhookMintOut(**base.model_dump(), secret=secret)


@app.patch("/api/webhooks/{webhook_id}", response_model=WebhookOut)
def update_webhook(
    webhook_id: str,
    payload: WebhookUpdateIn,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> WebhookOut:
    require_human(actor)
    w = db.get(Webhook, webhook_id)
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    data = payload.model_dump(exclude_unset=True)
    if "events" in data:
        w.events_json = json.dumps(data.pop("events") or ["*"])
    for k, v in data.items():
        if k in ("name", "url") and isinstance(v, str):
            v = v.strip()
        setattr(w, k, v)
    db.commit()
    db.refresh(w)
    return _serialize_webhook(w)


@app.delete("/api/webhooks/{webhook_id}")
def delete_webhook(
    webhook_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, bool]:
    require_human(actor)
    w = db.get(Webhook, webhook_id)
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    db.delete(w)
    db.commit()
    return {"ok": True}


@app.post("/api/webhooks/{webhook_id}/test", response_model=WebhookDeliveryOut)
async def test_webhook(
    webhook_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    webhooks: WebhookDispatcher = Depends(get_webhooks),
) -> WebhookDeliveryOut:
    require_human(actor)
    w = db.get(Webhook, webhook_id)
    if not w:
        raise HTTPException(status_code=404, detail="Webhook not found")
    d = await webhooks.send_test(w)
    return WebhookDeliveryOut(
        id=d.id,
        webhook_id=d.webhook_id,
        event_type=d.event_type,
        status_code=d.status_code,
        ok=d.ok,
        error=d.error,
        attempts=d.attempts,
        created_at=d.created_at,
        delivered_at=d.delivered_at,
    )


@app.get("/api/webhooks/{webhook_id}/deliveries", response_model=list[WebhookDeliveryOut])
def list_webhook_deliveries(
    webhook_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[WebhookDeliveryOut]:
    require_human(actor)
    rows = (
        db.query(WebhookDelivery)
        .filter(WebhookDelivery.webhook_id == webhook_id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        WebhookDeliveryOut(
            id=d.id,
            webhook_id=d.webhook_id,
            event_type=d.event_type,
            status_code=d.status_code,
            ok=d.ok,
            error=d.error,
            attempts=d.attempts,
            created_at=d.created_at,
            delivered_at=d.delivered_at,
        )
        for d in rows
    ]


# --- Static SPA serving ---

dist_path = Path(settings.frontend_dist)
if (dist_path / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(dist_path / "assets")), name="assets")


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path == "mcp" or full_path.startswith("mcp/"):
        raise HTTPException(status_code=404, detail="Not found")
    index_file = dist_path / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return {"app": "reWORK", "status": "api_only", "hint": "Build frontend in ./frontend"}

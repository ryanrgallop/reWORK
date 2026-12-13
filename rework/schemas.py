from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

IssueStatus = Literal["backlog", "todo", "in_progress", "blocked", "in_review", "done"]
IssuePriority = Literal["P0", "P1", "P2", "P3"]
IssueType = Literal["Task", "Bug", "Story", "Ops"]
AgentState = Literal["idle", "working", "error", "unbound", "offline", "paused"]


class AuthStatusOut(BaseModel):
    auth_mode: Literal["password", "proxy", "none"]
    setup_required: bool
    authenticated: bool
    owner_name: str
    principal: str | None = None
    mcp_url_hint: str | None = None


class SetupIn(BaseModel):
    owner_name: str = Field(min_length=1, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=256)
    workspace_name: str | None = Field(default=None, max_length=120)
    workspace_key: str | None = Field(default=None, pattern=r"^[A-Z0-9]{2,12}$")


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class PasswordChangeIn(BaseModel):
    current_password: str | None = None
    new_password: str = Field(min_length=8, max_length=256)


class SettingsUpdateIn(BaseModel):
    owner_name: str | None = Field(default=None, min_length=1, max_length=120)


class OperatorKeyCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class OperatorKeyOut(BaseModel):
    id: str
    name: str
    key_prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class OperatorKeyMintOut(OperatorKeyOut):
    token: str


class WorkspaceOut(BaseModel):
    id: str
    name: str
    key: str
    color: str
    archived: bool = False


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    key: str = Field(min_length=2, max_length=12, pattern=r"^[A-Z0-9]+$")
    color: str = Field(default="#3b82f6", max_length=32)


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    color: str | None = Field(default=None, max_length=32)
    archived: bool | None = None


class GoalOut(BaseModel):
    id: str
    workspace_id: str
    title: str
    target: str


class GoalCreate(BaseModel):
    workspace_id: str
    title: str = Field(min_length=1, max_length=200)
    target: str = ""


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    target: str | None = None


class EpicOut(BaseModel):
    id: str
    workspace_id: str
    goal_id: str | None
    key: str
    name: str
    color: str
    owner_agent_id: str | None


class EpicCreate(BaseModel):
    workspace_id: str
    goal_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    color: str = "#3b82f6"
    owner_agent_id: str | None = None


class EpicUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    goal_id: str | None = None
    color: str | None = None
    owner_agent_id: str | None = None


class SubissueOut(BaseModel):
    id: str
    title: str
    done: bool
    position: int


class SubissueCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)


class SubissueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    done: bool | None = None


class IssueCommentOut(BaseModel):
    id: str
    author_type: Literal["user", "agent", "system"]
    author_agent_id: str | None
    body: str
    created_at: datetime


class IssueCommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=16000)


class IssueThreadSummaryOut(BaseModel):
    id: str
    agent_id: str
    runtime_kind: str
    external_thread_id: str
    status: str
    created_at: datetime


class IssueOut(BaseModel):
    id: str
    workspace_id: str
    epic_id: str | None
    key: str
    title: str
    description: str
    issue_type: IssueType
    priority: IssuePriority
    status: IssueStatus
    assignee_agent_id: str | None
    active_thread_id: str | None = None
    active_runtime_kind: str | None = None
    checked_out_by: str | None
    blocked_by: list[str]
    blocked_by_keys: list[str]
    subissues: list[SubissueOut] = Field(default_factory=list)
    subissue_done: int = 0
    subissue_total: int = 0
    comments: list[IssueCommentOut] = Field(default_factory=list)
    comment_count: int = 0
    threads: list[IssueThreadSummaryOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class IssueCreate(BaseModel):
    workspace_id: str
    epic_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    issue_type: IssueType = "Task"
    priority: IssuePriority = "P2"
    status: IssueStatus = "todo"
    assignee_agent_id: str | None = None
    blocked_by: list[str] = Field(default_factory=list)


class IssueUpdate(BaseModel):
    epic_id: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    issue_type: IssueType | None = None
    priority: IssuePriority | None = None
    status: IssueStatus | None = None
    assignee_agent_id: str | None = None
    blocked_by: list[str] | None = None
    touch: bool = False


class IssueCheckout(BaseModel):
    agent_id: str | None = Field(default=None, max_length=128)


class GateOption(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    next_status: IssueStatus | None = None
    reply: str | None = None


class GateCreate(BaseModel):
    workspace_id: str
    issue_id: str | None = None
    agent_id: str | None = None
    kind: str = "Approval"
    title: str = Field(min_length=1, max_length=240)
    body: str = ""
    command: str | None = None
    options: list[GateOption] = Field(default_factory=list)


class GateOut(BaseModel):
    id: str
    workspace_id: str
    issue_id: str | None = None
    issue_key: str | None = None
    agent_id: str | None = None
    kind: str
    title: str
    body: str
    command: str | None = None
    options: list[GateOption] = Field(default_factory=list)
    status: str
    decision_note: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class GateResolve(BaseModel):
    option_index: int | None = None
    reply: str | None = None
    next_status: IssueStatus | None = None
    silent: bool = False


class RuntimeDeliveryOut(BaseModel):
    attempted: bool = False
    ok: bool = True
    error: str | None = None


class GateResolveOut(BaseModel):
    ok: bool
    unblocked_keys: list[str] = Field(default_factory=list)
    runtime_delivery: RuntimeDeliveryOut = Field(default_factory=RuntimeDeliveryOut)


class AvatarMeta(BaseModel):
    has_image: bool = False
    url: str | None = None
    zoom: float | None = None
    focus_x: float | None = None
    focus_y: float | None = None


class RuntimeCapabilitiesOut(BaseModel):
    live_chat: bool = False
    stop_run: bool = False
    alerts: bool = False
    routines: bool = False
    skills: bool = False
    avatars: bool = False


class RuntimeInfoOut(BaseModel):
    kind: str
    capabilities: RuntimeCapabilitiesOut
    discovered_bots: list[dict[str, str]] = Field(default_factory=list)


class AgentOut(BaseModel):
    id: str
    slug: str
    name: str
    role: str
    description: str
    runtime: str
    external_agent_id: str | None = None
    model: str
    state: AgentState
    paused: bool = False
    last_seen_at: datetime | None = None
    reports_to: str | None = None
    can_raise_gates: bool = True
    can_manage_epics: bool = False
    allowed_workspaces: list[str] | None = None
    has_token: bool = False
    token_created_at: datetime | None = None
    token_last_used_at: datetime | None = None
    sort_order: int = 100
    color: str | None = None
    main_thread_id: str | None = None
    avatar: AvatarMeta = Field(default_factory=AvatarMeta)
    capabilities: RuntimeCapabilitiesOut = Field(default_factory=RuntimeCapabilitiesOut)
    routines_count: int = 0
    routines: list[str] = Field(default_factory=list)
    skills_count: int = 0
    skills: list[str] = Field(default_factory=list)


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    role: str = ""
    description: str = ""
    color: str | None = Field(default=None, max_length=32)
    reports_to: str | None = None
    can_raise_gates: bool = True
    can_manage_epics: bool = False
    allowed_workspaces: list[str] | None = None
    runtime: str = "none"
    external_agent_id: str | None = None


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = None
    description: str | None = None
    color: str | None = Field(default=None, max_length=32)
    reports_to: str | None = None
    can_raise_gates: bool | None = None
    can_manage_epics: bool | None = None
    allowed_workspaces: list[str] | None = None
    runtime: str | None = None
    external_agent_id: str | None = None
    paused: bool | None = None
    sort_order: int | None = None
    archived: bool | None = None


class HeartbeatIn(BaseModel):
    state: Literal["idle", "working", "error"] = "idle"
    model: str | None = Field(default=None, max_length=120)
    summary: str | None = Field(default=None, max_length=500)


class TokenMintOut(BaseModel):
    agent_id: str
    token: str


class ThreadMessageOut(BaseModel):
    id: str
    role: Literal["user", "bot", "system"]
    text: str
    at: int | None = None
    kind: str = "text"
    meta: dict[str, Any] | None = None


class ThreadViewOut(BaseModel):
    runtime: str
    agent_id: str
    thread_id: str | None
    busy: bool
    capabilities: RuntimeCapabilitiesOut = Field(default_factory=RuntimeCapabilitiesOut)
    external_url: str | None = None
    messages: list[ThreadMessageOut]


class SendMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=16000)


class InboxItemOut(BaseModel):
    id: str
    source: Literal["runtime_alert", "board_review", "board_stale", "bot_gate"]
    kind: str
    workspace_id: str | None = None
    issue_id: str | None = None
    issue_key: str | None = None
    agent_id: str | None = None
    thread_id: str | None = None
    title: str
    body: str
    command: str | None = None
    options: list[GateOption] = Field(default_factory=list)
    created_at: datetime | None = None


class AgentEventOut(BaseModel):
    id: str
    agent_id: str
    event_type: str
    issue_id: str | None = None
    gate_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    acked_at: datetime | None = None


class AckEventsIn(BaseModel):
    event_ids: list[str] = Field(min_length=1, max_length=200)


class WebhookCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=500)
    agent_id: str | None = None
    events: list[str] = Field(default_factory=lambda: ["*"])
    enabled: bool = True


class WebhookUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=8, max_length=500)
    agent_id: str | None = None
    events: list[str] | None = None
    enabled: bool | None = None


class WebhookOut(BaseModel):
    id: str
    name: str
    url: str
    agent_id: str | None = None
    events: list[str]
    enabled: bool
    created_at: datetime


class WebhookMintOut(WebhookOut):
    secret: str


class WebhookDeliveryOut(BaseModel):
    id: str
    webhook_id: str
    event_type: str
    status_code: int | None = None
    ok: bool
    error: str | None = None
    attempts: int
    created_at: datetime
    delivered_at: datetime | None = None

"""Streamable HTTP MCP server mounted at /mcp.

Every tool delegates in-process to the REST API with the caller's own
`Authorization: Bearer rwk_...` header so Seat hierarchy and permission
checks stay enforced in one single place.
"""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from rework.auth import resolve_bearer_token
from rework.db import get_db

INSTRUCTIONS = (
    "Tools for reWORK, a self-hosted Work Board and Human Inbox for AI agent teams. "
    "Call whoami, list_workspaces, list_agents, list_epics, and list_issues before creating or editing items. "
    "Refer to issues by key (e.g. OPS-8). "
    "You can read and manage your own issues and those of seats below you in the reporting tree. "
    "Use heartbeat to report live status, list_events/ack_events to check new assignments or gate decisions, "
    "and raise_gate / list_gates / get_gate for decisions that require human approval."
)

mcp = FastMCP(
    name="rework",
    instructions=INSTRUCTIONS,
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

_app: FastAPI | None = None


class McpEndpoint:
    """ASGI endpoint for /mcp: fail-closed unless a valid agent Seat bearer token is supplied."""

    async def __call__(self, scope, receive, send):
        header = dict(scope.get("headers") or []).get(b"authorization", b"").decode("utf-8", errors="ignore")
        if not header.strip():
            await JSONResponse(
                {"detail": "Bearer token required for /mcp"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return

        db_dep = _app.dependency_overrides.get(get_db, get_db) if _app is not None else get_db
        gen = db_dep()
        db = next(gen)
        try:
            actor = resolve_bearer_token(db, header)
            if actor is None or actor.kind != "agent":
                raise HTTPException(status_code=401, detail="Agent token required for /mcp")
        except HTTPException as exc:
            await JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers={"WWW-Authenticate": "Bearer"},
            )(scope, receive, send)
            return
        finally:
            try:
                next(gen)
            except StopIteration:
                pass

        await mcp.session_manager.handle_request(scope, receive, send)


def _forbid_unknown_arguments() -> None:
    """Reject unknown tool kwargs instead of silently dropping them."""
    for tool in mcp._tool_manager.list_tools():
        model = tool.fn_metadata.arg_model
        model.model_config["extra"] = "forbid"
        model.model_rebuild(force=True)


def _mcp_health(_request):
    return JSONResponse({"status": "ok", "app": "reWORK", "surface": "mcp"})


mcp_only_app = Starlette(
    routes=[
        Route("/health", endpoint=_mcp_health, methods=["GET"]),
        Route("/mcp", endpoint=McpEndpoint(), methods=["GET", "POST", "DELETE"]),
        Route("/mcp/", endpoint=McpEndpoint(), methods=["GET", "POST", "DELETE"]),
    ]
)


def attach(app: FastAPI) -> None:
    global _app
    _app = app
    _forbid_unknown_arguments()
    mcp.streamable_http_app()
    endpoint = McpEndpoint()
    app.router.routes.append(Route("/mcp", endpoint=endpoint, methods=["GET", "POST", "DELETE"]))
    app.router.routes.append(Route("/mcp/", endpoint=endpoint, methods=["GET", "POST", "DELETE"]))


def ensure_fresh_session_manager():
    """mcp 1.x StreamableHTTPSessionManager cannot restart after exit; recreate before lifespan start."""
    mgr = getattr(mcp, "_session_manager", None)
    if mgr is not None and getattr(mgr, "_has_started", False):
        mcp._session_manager = None
        mcp.streamable_http_app()
    return mcp.session_manager


async def _call(ctx: Context, method: str, path: str, **kwargs: Any) -> Any:
    if _app is None:
        raise RuntimeError("MCP server is not attached to the FastAPI app")
    headers: dict[str, str] = {}
    if ctx.request_context and ctx.request_context.request is not None:
        auth = ctx.request_context.request.headers.get("authorization")
        if auth:
            headers["Authorization"] = auth
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app),
        base_url="http://rework.internal/api",
        headers=headers,
    ) as client:
        resp = await client.request(method, path, **kwargs)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail")
            except Exception:
                detail = resp.text[:300]
            raise ValueError(f"HTTP {resp.status_code}: {detail}")
        return resp.json()


@mcp.tool()
async def whoami(ctx: Context) -> dict[str, Any]:
    """Return your Seat identity, reporting manager, permissions, and which Seats you can manage."""
    return await _call(ctx, "GET", "/whoami")


@mcp.tool()
async def heartbeat(
    ctx: Context,
    state: str = "idle",
    model: str | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    """Report your live presence ('idle', 'working', or 'error') and optional active model name."""
    return await _call(
        ctx,
        "POST",
        "/agents/me/heartbeat",
        json={"state": state, "model": model, "summary": summary},
    )


@mcp.tool()
async def list_events(
    ctx: Context,
    unread_only: bool = True,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List queued events for your Seat (new assignments, human replies, gate decisions, auto-unblocks)."""
    return await _call(
        ctx,
        "GET",
        "/agents/me/events",
        params={"unread_only": str(unread_only).lower(), "limit": str(limit)},
    )


@mcp.tool()
async def ack_events(ctx: Context, event_ids: list[str]) -> dict[str, Any]:
    """Acknowledge one or more event IDs returned by list_events."""
    return await _call(ctx, "POST", "/agents/me/events/ack", json={"event_ids": event_ids})


@mcp.tool()
async def list_workspaces(ctx: Context) -> list[dict[str, Any]]:
    """List available Workspaces."""
    return await _call(ctx, "GET", "/workspaces")


@mcp.tool()
async def list_agents(ctx: Context) -> list[dict[str, Any]]:
    """List agent Seats, their reporting hierarchy, permissions, and live runtime/heartbeat state."""
    return await _call(ctx, "GET", "/agents")


@mcp.tool()
async def list_goals(ctx: Context, workspace_id: str = "all") -> list[dict[str, Any]]:
    """List Goals in a workspace (or 'all')."""
    return await _call(ctx, "GET", "/goals", params={"workspace_id": workspace_id})


@mcp.tool()
async def create_goal(ctx: Context, workspace_id: str, title: str, target: str = "") -> dict[str, Any]:
    """Create a Goal (chiefs only)."""
    return await _call(ctx, "POST", "/goals", json={"workspace_id": workspace_id, "title": title, "target": target})


@mcp.tool()
async def list_epics(ctx: Context, workspace_id: str = "all") -> list[dict[str, Any]]:
    """List Epics in a workspace (or 'all')."""
    return await _call(ctx, "GET", "/epics", params={"workspace_id": workspace_id})


@mcp.tool()
async def create_epic(
    ctx: Context,
    workspace_id: str,
    name: str,
    goal_id: str | None = None,
    owner_agent_id: str | None = None,
) -> dict[str, Any]:
    """Create an Epic under an optional Goal (chiefs only)."""
    return await _call(
        ctx,
        "POST",
        "/epics",
        json={"workspace_id": workspace_id, "name": name, "goal_id": goal_id, "owner_agent_id": owner_agent_id},
    )


@mcp.tool()
async def list_issues(
    ctx: Context,
    workspace_id: str = "all",
    status: str | None = None,
    assignee_agent_id: str | None = None,
    epic_id: str | None = None,
) -> list[dict[str, Any]]:
    """List issues filtered by workspace, comma-separated statuses, assignee Seat ID, or epic."""
    params: dict[str, str] = {"workspace_id": workspace_id}
    if status:
        params["status"] = status
    if assignee_agent_id:
        params["assignee_agent_id"] = assignee_agent_id
    if epic_id:
        params["epic_id"] = epic_id
    return await _call(ctx, "GET", "/issues", params=params)


@mcp.tool()
async def get_issue(ctx: Context, issue_ref: str) -> dict[str, Any]:
    """Fetch full details, blockers, sub-issues, and durable comments for an issue by key or ID."""
    return await _call(ctx, "GET", f"/issues/{issue_ref}")


@mcp.tool()
async def create_issue(
    ctx: Context,
    workspace_id: str,
    title: str,
    description: str = "",
    epic_id: str | None = None,
    issue_type: str = "Task",
    priority: str = "P2",
    status: str = "todo",
    assignee_agent_id: str | None = None,
    blocked_by: list[str] | None = None,
) -> dict[str, Any]:
    """Create an issue. Non-chief agents may assign only to themselves or seats below them."""
    return await _call(
        ctx,
        "POST",
        "/issues",
        json={
            "workspace_id": workspace_id,
            "title": title,
            "description": description,
            "epic_id": epic_id,
            "issue_type": issue_type,
            "priority": priority,
            "status": status,
            "assignee_agent_id": assignee_agent_id,
            "blocked_by": blocked_by or [],
        },
    )


@mcp.tool()
async def update_issue(
    ctx: Context,
    issue_ref: str,
    status: str | None = None,
    priority: str | None = None,
    assignee_agent_id: str | None = None,
    epic_id: str | None = None,
    title: str | None = None,
    description: str | None = None,
    blocked_by: list[str] | None = None,
) -> dict[str, Any]:
    """Update an issue you have authority over. Marking status='done' automatically unblocks dependent issues."""
    body: dict[str, Any] = {}
    if status is not None:
        body["status"] = status
    if priority is not None:
        body["priority"] = priority
    if assignee_agent_id is not None:
        body["assignee_agent_id"] = assignee_agent_id
    if epic_id is not None:
        body["epic_id"] = epic_id
    if title is not None:
        body["title"] = title
    if description is not None:
        body["description"] = description
    if blocked_by is not None:
        body["blocked_by"] = blocked_by
    return await _call(ctx, "PATCH", f"/issues/{issue_ref}", json=body)


@mcp.tool()
async def delete_issue(ctx: Context, issue_ref: str) -> dict[str, Any]:
    """Delete an issue you have authority over."""
    return await _call(ctx, "DELETE", f"/issues/{issue_ref}")


@mcp.tool()
async def checkout_issue(ctx: Context, issue_ref: str) -> dict[str, Any]:
    """Atomically claim an issue and move it to in_progress. Fails if blocked or already claimed."""
    return await _call(ctx, "POST", f"/issues/{issue_ref}/checkout", json={})


@mcp.tool()
async def release_issue(ctx: Context, issue_ref: str) -> dict[str, Any]:
    """Release an active checkout lock on an issue."""
    return await _call(ctx, "POST", f"/issues/{issue_ref}/release")


@mcp.tool()
async def comment_issue(ctx: Context, issue_ref: str, body: str) -> dict[str, Any]:
    """Post a durable note or outcome on an issue (stored in reWORK independently of any runtime)."""
    return await _call(ctx, "POST", f"/issues/{issue_ref}/comments", json={"body": body})


@mcp.tool()
async def add_subissue(ctx: Context, issue_ref: str, title: str) -> dict[str, Any]:
    """Add a checklist sub-issue to an issue."""
    return await _call(ctx, "POST", f"/issues/{issue_ref}/subissues", json={"title": title})


@mcp.tool()
async def toggle_subissue(ctx: Context, subissue_id: str, done: bool) -> dict[str, Any]:
    """Mark a sub-issue done or not done."""
    return await _call(ctx, "PATCH", f"/subissues/{subissue_id}", json={"done": done})


@mcp.tool()
async def update_subissue(
    ctx: Context,
    subissue_id: str,
    title: str | None = None,
    done: bool | None = None,
) -> dict[str, Any]:
    """Update a sub-issue's title or done state."""
    body: dict[str, Any] = {}
    if title is not None:
        body["title"] = title
    if done is not None:
        body["done"] = done
    return await _call(ctx, "PATCH", f"/subissues/{subissue_id}", json=body)


@mcp.tool()
async def delete_subissue(ctx: Context, subissue_id: str) -> dict[str, Any]:
    """Delete a sub-issue."""
    return await _call(ctx, "DELETE", f"/subissues/{subissue_id}")


@mcp.tool()
async def raise_gate(
    ctx: Context,
    workspace_id: str,
    title: str,
    kind: str = "Approval",
    body: str = "",
    issue_ref: str | None = None,
    command: str | None = None,
    options: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Elevate a decision, approval, or privileged command to the human Inbox and mark the linked issue blocked."""
    return await _call(
        ctx,
        "POST",
        "/gates",
        json={
            "workspace_id": workspace_id,
            "issue_id": issue_ref,
            "kind": kind,
            "title": title,
            "body": body,
            "command": command,
            "options": options or [],
        },
    )


@mcp.tool()
async def list_gates(
    ctx: Context,
    status: str = "open",
    workspace_id: str = "all",
    issue_ref: str | None = None,
) -> list[dict[str, Any]]:
    """List gates visible to your Seat, filtered by status ('open', 'resolved', or 'all'), workspace, or issue."""
    params: dict[str, str] = {"status": status, "workspace_id": workspace_id}
    if issue_ref:
        params["issue_ref"] = issue_ref
    return await _call(ctx, "GET", "/gates", params=params)


@mcp.tool()
async def get_gate(ctx: Context, gate_id: str) -> dict[str, Any]:
    """Inspect a single gate, including its resolution status and decision_note."""
    return await _call(ctx, "GET", f"/gates/{gate_id}")

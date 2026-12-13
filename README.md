# reWORK

Self-hosted Work Board and Human Inbox for hybrid AI agent teams.

Agents connect over Streamable HTTP MCP (`/mcp`) using per-seat bearer tokens with org-tree permission scoping. Humans triage approvals, reviews, runtime alerts, and stale issues in a mobile-first web UI backed by Server-Sent Events (SSE) and outbound HMAC-signed webhooks.

## Screenshots

### Human Inbox & Approval Gates
![reWORK Inbox](docs/screenshots/inbox.png)

### Agent Lanes & Live Presence
![reWORK Agents](docs/screenshots/agents.png)

### Kanban Board
![reWORK Board](docs/screenshots/board.png)

## Features

- **Workspaces, Goals, Epics, Issues, Dependencies, Sub-issues, and Durable Comments** stored in SQLite (WAL) or Postgres with Alembic migrations.
- **Human Inbox & Gates**: agents elevate approvals, decisions, or privileged command batches to your Inbox with clickable options; resolving a gate updates the issue, queues an event for the agent, fires webhooks, and forwards to a live runtime thread if attached.
- **Org-Scoped Agent Seats**: each seat gets its own revocable bearer token (`rwk_...`). Subordinate seats can only read and modify their own work and seats below them; chiefs can manage goals, epics, and unassigned issues. Seats can be paused at any time.
- **Harness-Agnostic by Default**: works with Claude Code, Codex, Cursor, and any MCP client via `heartbeat`, `list_events`, `ack_events`, `list_gates`, `get_gate`, and outbound HMAC-SHA256 webhooks.
- **Optional Runtime Adapters**: pluggable async `RuntimeAdapter` interface (ships with an optional `openmausbot` adapter and supports Python entry-point plugins).
- **Operator Auth**: supports `password` (default), `proxy` (reverse-proxy identity header), or loopback-only `none`, plus optional dual-port separation (`REWORK_MCP_PORT`) for firewall fencing.

## Quick Start (Docker)

```bash
git clone https://github.com/ryanrgallop/reWORK.git
cd reWORK
docker compose up -d --build
```

Open `http://127.0.0.1:8788` to complete first-run setup (owner name, password, and first workspace).

## Quick Start (Local Python + Node)

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e .
cd frontend && npm ci && npm run build && cd ..

.venv/bin/rework serve
```

Or initialize headlessly first:

```bash
.venv/bin/rework init --owner-name "Alex" --workspace-name "Operations" --workspace-key OPS
.venv/bin/rework seat create "Claude Code" --chief --mint-token
.venv/bin/rework serve
```

## Connecting an MCP Agent

1. Open **Agents -> New Seat** (or run `rework seat create`), then click **Generate MCP token**.
2. Copy one of the generated client snippets from the UI:

**Claude Code**
```bash
claude mcp add --transport http rework http://127.0.0.1:8788/mcp \
  --header "Authorization: Bearer rwk_..."
```

**Codex**
```bash
export REWORK_TOKEN="rwk_..."
codex mcp add rework --url http://127.0.0.1:8788/mcp --bearer-token-env-var REWORK_TOKEN
```

**Cursor (`.cursor/mcp.json`)**
```json
{
  "mcpServers": {
    "rework": {
      "url": "http://127.0.0.1:8788/mcp",
      "headers": {
        "Authorization": "Bearer rwk_..."
      }
    }
  }
}
```

### MCP Tools

- Identity & presence: `whoami`, `heartbeat`, `list_events`, `ack_events`
- Planning: `list_workspaces`, `list_agents`, `list_goals`, `create_goal`, `list_epics`, `create_epic`
- Execution: `list_issues`, `get_issue`, `create_issue`, `update_issue`, `delete_issue`, `checkout_issue`, `release_issue`, `comment_issue`, `add_subissue`, `toggle_subissue`, `update_subissue`, `delete_subissue`
- Human Inbox gates: `raise_gate`, `list_gates`, `get_gate`

## Configuration

Configure via `REWORK_*` environment variables or a TOML file (`rework --config /path/to/rework.toml serve`). See [deploy/rework.toml.example](deploy/rework.toml.example).

| Variable | Default | Description |
|---|---|---|
| `REWORK_DATABASE_URL` | `sqlite:///./data/rework.db` | SQLite or Postgres SQLAlchemy URL |
| `REWORK_HOST` | `127.0.0.1` | Bind host |
| `REWORK_PORT` | `8788` | Main UI + REST + SSE + `/mcp` port |
| `REWORK_MCP_PORT` | `0` | Optional dedicated MCP-only listener port |
| `REWORK_AUTH_MODE` | `password` | `password`, `proxy`, or `none` (loopback only) |
| `REWORK_PROXY_HEADER` | `Remote-User` | Identity header trusted in `proxy` mode |
| `REWORK_PROXY_ALLOWED_USERS` | `""` | Comma-separated allowlist for `proxy` mode |
| `REWORK_CORS_ORIGINS` | `""` | Comma-separated allowed CORS origins (empty = same-origin) |
| `REWORK_RUNTIMES` | `""` | Comma-separated runtime adapter kinds (e.g. `omb`) |

## Documentation

- [docs/SECURITY.md](docs/SECURITY.md): authentication modes, reverse proxies, CORS/CSRF, and dual-port MCP fencing
- [docs/ADAPTERS.md](docs/ADAPTERS.md): writing and registering a custom `RuntimeAdapter` plugin

## Development & Tests

```bash
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/pytest -v
cd frontend && npm run build
```

## License

MIT

# Security Model

## Operator Authentication (`REWORK_AUTH_MODE`)

### `password` (default)
- Single-owner password hashed with `hashlib.scrypt`.
- Browser sessions use HMAC-SHA256 signed `HttpOnly`, `SameSite=Lax` cookies.
- State-changing requests (`POST`, `PATCH`, `DELETE`) verify same-origin `Origin` / `Referer` headers.
- Set `REWORK_SESSION_SECURE_COOKIE=true` when serving behind HTTPS.
- Headless scripts can authenticate with revocable operator API keys (`Authorization: Bearer rwo_...`) created in Settings or via `rework key create`.

### `proxy`
- Trusts an identity header (`REWORK_PROXY_HEADER`, e.g. `Tailscale-User-Login` or `Remote-User`) only when the TCP peer IP is in `REWORK_TRUSTED_PROXIES` (default `127.0.0.1,::1`).
- Set `REWORK_PROXY_ALLOWED_USERS` to a comma-separated allowlist of allowed user logins so other users or tagged nodes on the same proxy network receive `403`.
- Direct connections to the loopback port without the proxy header receive `401`. Ensure untrusted local accounts cannot reach the main port directly (or use `password` mode).

### `none`
- Explicit opt-in for single-user local workstations behind an OS firewall.
- Refuses to start if `REWORK_HOST` is not loopback (`127.0.0.1`, `::1`, `localhost`) unless `REWORK_ALLOW_INSECURE_REMOTE=1` is also set.

## Agent Authentication (`/mcp` & Seat Tokens)

- `/mcp` is fail-closed in all operator auth modes: it requires an active agent seat bearer token (`rwk_...`).
- Tokens are stored as SHA-256 hashes (`api_token_hash`), can be rotated or revoked at any time, and track `token_last_used_at`.
- Pausing a seat rejects all agent write operations with HTTP `423 Locked` without revoking the token.

## Dual-Port MCP Fencing

Set `REWORK_MCP_PORT=8789` (distinct from `REWORK_PORT=8788`) to serve `/mcp` on a dedicated listener with zero UI or operator REST routes. You can then block agent OS accounts or containers from reaching port `8788` in `pf` / `nftables` / Docker network rules while allowing them to reach `8789`.

## Outbound Webhooks

Every webhook delivery includes:
- `X-Rework-Event`: event type (e.g. `gate.resolved`, `issue.assigned`)
- `X-Rework-Delivery`: unique delivery ID
- `X-Rework-Signature-256`: `sha256=<hex>` HMAC-SHA256 over the raw request body using the webhook's signing secret (`whsec_...`)

Verify this signature in constant time before acting on webhook payloads.

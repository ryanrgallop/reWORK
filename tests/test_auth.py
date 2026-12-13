from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rework.config import Settings
from rework.main import app
from tests.conftest import make_test_env


def test_none_mode_refuses_off_loopback():
    cfg = Settings(auth_mode="none", host="0.0.0.0")
    with pytest.raises(RuntimeError, match="refuses to bind off loopback"):
        cfg.validate_startup()

    cfg_override = Settings(auth_mode="none", host="0.0.0.0", allow_insecure_remote=True)
    cfg_override.validate_startup()


def test_password_mode_setup_login_cookie_csrf_and_operator_key(tmp_path: Path):
    eng, *_ = make_test_env(tmp_path, auth_mode="password")
    try:
        with TestClient(app) as client:
            st = client.get("/api/auth/status").json()
            assert st["auth_mode"] == "password"
            assert st["setup_required"] is True
            assert st["authenticated"] is False

            # Protected endpoint rejects unauthenticated requests.
            assert client.get("/api/workspaces").status_code == 401

            # Complete first-run setup.
            resp = client.post(
                "/api/auth/setup",
                json={
                    "owner_name": "Alex",
                    "password": "correct-horse-battery",
                    "workspace_name": "Core",
                    "workspace_key": "CORE",
                },
            )
            assert resp.status_code == 200
            assert resp.json()["authenticated"] is True
            assert resp.json()["owner_name"] == "Alex"

            # Setup cannot run twice.
            assert client.post("/api/auth/setup", json={"owner_name": "Evil", "password": "other-password"}).status_code == 409

            # Cookie allows authenticated GET and same-origin POST.
            ws = client.get("/api/workspaces")
            assert ws.status_code == 200
            assert len(ws.json()) == 1
            assert ws.json()[0]["key"] == "CORE"

            # Cross-origin mutation rejected by CSRF origin check.
            csrf = client.post(
                "/api/workspaces",
                json={"name": "Hack", "key": "HACK"},
                headers={"Origin": "https://evil.example"},
            )
            assert csrf.status_code == 403

            # Operator API key works without cookies.
            minted = client.post("/api/operator-keys", json={"name": "CI Script"})
            assert minted.status_code == 201
            op_token = minted.json()["token"]
            assert op_token.startswith("rwo_")
            key_id = minted.json()["id"]

            # Logout clears cookie.
            assert client.post("/api/auth/logout").status_code == 200
            assert client.get("/api/workspaces").status_code == 401

            # Operator key authenticates cleanly.
            r_key = client.get("/api/workspaces", headers={"Authorization": f"Bearer {op_token}"})
            assert r_key.status_code == 200

            # Login with wrong password fails, right password succeeds.
            assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
            assert client.post("/api/auth/login", json={"password": "correct-horse-battery"}).status_code == 200

            # Revoke operator key.
            assert client.delete(f"/api/operator-keys/{key_id}").status_code == 200
            assert client.post("/api/auth/logout").status_code == 200
            assert client.get("/api/workspaces", headers={"Authorization": f"Bearer {op_token}"}).status_code == 401
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_proxy_mode_header_and_allowlist(tmp_path: Path):
    eng, *_ = make_test_env(
        tmp_path,
        auth_mode="proxy",
        proxy_header="Tailscale-User-Login",
        proxy_allowed_users="alice@example.com",
        trusted_proxies="127.0.0.1,::1",
    )
    try:
        with TestClient(app) as client:
            # Missing header -> 401
            assert client.get("/api/workspaces").status_code == 401

            # Disallowed user -> 403
            r_forbid = client.get("/api/workspaces", headers={"Tailscale-User-Login": "bob@example.com"})
            assert r_forbid.status_code == 403

            # Allowed user with X-Forwarded-For from a reverse proxy on loopback -> 200
            r_ok = client.get(
                "/api/workspaces",
                headers={
                    "Tailscale-User-Login": "alice@example.com",
                    "X-Forwarded-For": "198.51.100.10",
                },
            )
            assert r_ok.status_code == 200
            st = client.get("/api/auth/status", headers={"Tailscale-User-Login": "alice@example.com"}).json()
            assert st["authenticated"] is True
            assert st["principal"] == "alice@example.com"
    finally:
        app.dependency_overrides.clear()
        eng.dispose()

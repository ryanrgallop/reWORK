from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from fastapi import HTTPException, Request, Response
from sqlalchemy.orm import Session

from rework.config import Settings, settings as default_settings
from rework.models import AgentSeat, AppSetting, OperatorKey, utcnow

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1


@dataclass
class Actor:
    kind: Literal["human", "agent"]
    seat: AgentSeat | None = None
    principal: str | None = None

    @property
    def agent_id(self) -> str | None:
        return self.seat.id if self.seat else None


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n_s, r_s, p_s, salt_b64, dk_b64 = stored.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def get_or_create_session_secret(db: Session) -> str:
    row = db.get(AppSetting, "session_secret")
    if row and row.value:
        return row.value
    secret = secrets.token_hex(32)
    db.merge(AppSetting(key="session_secret", value=secret, updated_at=utcnow()))
    db.commit()
    return secret


def sign_session(secret: str, subject: str, max_age_seconds: int) -> str:
    exp = int(time.time()) + max_age_seconds
    payload = json.dumps({"sub": subject, "exp": exp}, separators=(",", ":")).encode("utf-8")
    body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_session(secret: str, token: str) -> str | None:
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        return None
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    padded = body + "=" * (-len(body) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded))
    except Exception:
        return None
    if int(data.get("exp", 0)) < int(time.time()):
        return None
    sub = data.get("sub")
    return str(sub) if sub else None


def set_session_cookie(response: Response, db: Session, subject: str, cfg: Settings = default_settings) -> None:
    secret = get_or_create_session_secret(db)
    max_age = cfg.session_max_age_days * 86400
    cookie_val = sign_session(secret, subject, max_age)
    response.set_cookie(
        key=cfg.session_cookie_name,
        value=cookie_val,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=cfg.session_secure_cookie,
        path="/",
    )


def clear_session_cookie(response: Response, cfg: Settings = default_settings) -> None:
    response.delete_cookie(key=cfg.session_cookie_name, path="/")


def mint_operator_key(db: Session, name: str) -> tuple[OperatorKey, str]:
    raw = f"rwo_{secrets.token_urlsafe(32)}"
    key = OperatorKey(
        name=name.strip(),
        key_prefix=raw[:12],
        key_hash=hash_token(raw),
    )
    db.add(key)
    db.commit()
    db.refresh(key)
    return key, raw


def resolve_bearer_token(db: Session, auth_header: str | None) -> Actor | None:
    if not auth_header or not auth_header.strip():
        return None
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Invalid Authorization header")
    token = parts[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Empty bearer token")

    hashed = hash_token(token)
    if token.startswith("rwo_"):
        op_key = (
            db.query(OperatorKey)
            .filter(OperatorKey.key_hash == hashed, OperatorKey.revoked_at.is_(None))
            .first()
        )
        if not op_key:
            raise HTTPException(status_code=401, detail="Unknown or revoked operator key")
        op_key.last_used_at = utcnow()
        db.commit()
        return Actor(kind="human", seat=None, principal=f"key:{op_key.name}")

    seat = (
        db.query(AgentSeat)
        .filter(AgentSeat.api_token_hash == hashed, AgentSeat.archived.is_(False))
        .first()
    )
    if not seat:
        raise HTTPException(status_code=401, detail="Unknown or revoked agent token")
    seat.token_last_used_at = utcnow()
    db.commit()
    return Actor(kind="agent", seat=seat, principal=f"seat:{seat.slug}")


def _check_csrf_origin(request: Request, cfg: Settings) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    candidate = origin or referer
    if not candidate:
        return
    parsed = urlparse(candidate)
    req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
    cand_host = (parsed.netloc or "").lower()
    if not cand_host:
        return
    allowed = {urlparse(o).netloc.lower() for o in cfg.cors_origin_list}
    if req_host:
        allowed.add(req_host)
    if cand_host not in allowed:
        raise HTTPException(status_code=403, detail="Cross-origin request rejected")


def resolve_request_actor(
    request: Request,
    db: Session,
    cfg: Settings = default_settings,
    *,
    allow_unauthenticated: bool = False,
) -> Actor | None:
    """Resolve authenticated actor from Bearer token, session cookie, proxy header, or none mode."""
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.strip():
        return resolve_bearer_token(db, auth_header)

    if cfg.auth_mode == "none":
        _check_csrf_origin(request, cfg)
        return Actor(kind="human", seat=None, principal="local")

    if cfg.auth_mode == "proxy":
        client_host = request.client.host if request.client else ""
        # ASGITransport in tests uses "testclient"; treat as loopback only when explicitly trusted or testclient.
        trusted = cfg.trusted_proxy_set
        if client_host not in trusted and not (client_host == "testclient" and "127.0.0.1" in trusted):
            if allow_unauthenticated:
                return None
            raise HTTPException(status_code=401, detail="Direct access rejected: request must arrive via trusted proxy")
        user_val = (request.headers.get(cfg.proxy_header) or "").strip()
        if not user_val:
            if allow_unauthenticated:
                return None
            raise HTTPException(status_code=401, detail=f"Missing proxy identity header: {cfg.proxy_header}")
        allowed_users = cfg.proxy_allowed_user_set
        if allowed_users and user_val.lower() not in allowed_users:
            raise HTTPException(status_code=403, detail="Proxy user is not allowed to access this instance")
        _check_csrf_origin(request, cfg)
        return Actor(kind="human", seat=None, principal=user_val)

    # Default: password mode (HttpOnly signed session cookie)
    raw_cookie = request.cookies.get(cfg.session_cookie_name)
    if raw_cookie:
        secret = get_or_create_session_secret(db)
        subject = verify_session(secret, raw_cookie)
        if subject:
            _check_csrf_origin(request, cfg)
            return Actor(kind="human", seat=None, principal=subject)

    if allow_unauthenticated:
        return None
    raise HTTPException(status_code=401, detail="Authentication required")


def assert_not_paused(actor: Actor) -> None:
    if actor.kind == "agent" and actor.seat and actor.seat.paused:
        raise HTTPException(status_code=423, detail="Agent seat is paused by operator")

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from rework.auth import hash_password
from rework.config import Settings, settings as default_settings
from rework.models import AgentSeat, AppSetting, Workspace, utcnow


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row is not None else default


def set_setting(db: Session, key: str, value: str, *, commit: bool = True) -> None:
    db.merge(AppSetting(key=key, value=value, updated_at=utcnow()))
    if commit:
        db.commit()


def get_owner_seat(db: Session) -> AgentSeat | None:
    seat_id = get_setting(db, "owner_seat_id")
    if seat_id:
        seat = db.get(AgentSeat, seat_id)
        if seat:
            return seat
    return db.query(AgentSeat).filter(AgentSeat.runtime_kind == "human", AgentSeat.archived.is_(False)).first()


def get_owner_name(db: Session, cfg: Settings = default_settings) -> str:
    stored = get_setting(db, "owner_name")
    if stored:
        return stored
    seat = get_owner_seat(db)
    if seat and seat.name:
        return seat.name
    return cfg.owner_name


def ensure_owner_seat(db: Session, name: str | None = None, cfg: Settings = default_settings) -> AgentSeat:
    existing = get_owner_seat(db)
    target_name = (name or get_setting(db, "owner_name") or cfg.owner_name).strip() or "Owner"
    if existing is not None:
        if name and existing.name != target_name:
            existing.name = target_name
            existing.updated_at = utcnow()
            set_setting(db, "owner_name", target_name, commit=False)
            db.commit()
        elif get_setting(db, "owner_seat_id") != existing.id:
            set_setting(db, "owner_seat_id", existing.id, commit=False)
            set_setting(db, "owner_name", existing.name, commit=False)
            db.commit()
        return existing

    slug_base = re.sub(r"[^a-z0-9]+", "-", target_name.lower()).strip("-") or "owner"
    slug = slug_base
    if db.query(AgentSeat).filter(AgentSeat.slug == slug).first():
        slug = f"{slug_base}-owner"
    seat = AgentSeat(
        id=slug,
        slug=slug,
        name=target_name,
        role="Owner",
        description="Human owner and approver",
        color="#2563eb",
        reports_to_id=None,
        can_raise_gates=False,
        can_manage_epics=False,
        runtime_kind="human",
        external_agent_id=None,
        sort_order=-10,
    )
    db.add(seat)
    db.flush()
    set_setting(db, "owner_seat_id", seat.id, commit=False)
    set_setting(db, "owner_name", target_name, commit=False)
    db.commit()
    return seat


def is_setup_required(db: Session, cfg: Settings = default_settings) -> bool:
    if get_setting(db, "setup_completed") == "true":
        return False
    # Existing upgraded database (already has workspaces or human seat):
    # in proxy/none mode treat as already initialized; in password mode require password unless set via env.
    has_existing_data = db.query(Workspace).count() > 0 or get_owner_seat(db) is not None
    if cfg.auth_mode == "password":
        if get_setting(db, "password_hash"):
            set_setting(db, "setup_completed", "true")
            return False
        if cfg.admin_password:
            set_setting(db, "password_hash", hash_password(cfg.admin_password), commit=False)
            set_setting(db, "setup_completed", "true", commit=False)
            ensure_owner_seat(db, cfg=cfg)
            return False
        return True

    if has_existing_data:
        ensure_owner_seat(db, cfg=cfg)
        set_setting(db, "setup_completed", "true")
        return False
    return True

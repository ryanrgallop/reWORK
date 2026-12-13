from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from rework import __version__


def _set_config_env(config_path: str | None) -> None:
    if config_path:
        os.environ["REWORK_CONFIG"] = config_path


def _cmd_serve(args: argparse.Namespace) -> int:
    _set_config_env(args.config)
    from rework.server import serve

    asyncio.run(serve(host=args.host, port=args.port, mcp_port=args.mcp_port))
    return 0


def _cmd_db_upgrade(args: argparse.Namespace) -> int:
    _set_config_env(args.config)
    from rework.db import upgrade_database

    upgrade_database(database_url=args.database_url)
    print("Database upgraded to head.")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    _set_config_env(args.config)
    from rework.auth import hash_password
    from rework.config import settings
    from rework.db import SessionLocal, upgrade_database
    from rework.models import Workspace
    from rework.services.settings import ensure_owner_seat, set_setting

    upgrade_database()
    owner_name = args.owner_name or input("Owner display name [Owner]: ").strip() or "Owner"
    password = args.password
    if settings.auth_mode == "password" and not password:
        password = getpass.getpass("Operator password (min 8 chars): ")
        if len(password) < 8:
            print("Error: password must be at least 8 characters.", file=sys.stderr)
            return 1

    with SessionLocal() as db:
        ensure_owner_seat(db, name=owner_name)
        if password:
            set_setting(db, "password_hash", hash_password(password), commit=False)
        set_setting(db, "setup_completed", "true", commit=False)
        if args.workspace_name and args.workspace_key:
            key = args.workspace_key.upper()
            if not db.query(Workspace).filter(Workspace.key == key).first():
                db.add(Workspace(id=key.lower(), name=args.workspace_name, key=key, color="#3b82f6"))
        db.commit()
    print(f"Initialized reWORK for {owner_name}.")
    return 0


def _cmd_seat(args: argparse.Namespace) -> int:
    _set_config_env(args.config)
    from rework.db import SessionLocal, upgrade_database
    from rework.models import AgentSeat
    from rework.services.agents import encode_allowed_workspaces, mint_seat_token, resolve_seat, revoke_seat_token, slugify

    upgrade_database()
    with SessionLocal() as db:
        if args.seat_action == "list":
            rows = db.query(AgentSeat).filter(AgentSeat.archived.is_(False)).order_by(AgentSeat.sort_order, AgentSeat.name).all()
            for s in rows:
                tok = "yes" if s.api_token_hash else "no"
                paused = " [paused]" if s.paused else ""
                print(f"{s.slug:<18} {s.name:<20} runtime={s.runtime_kind:<8} token={tok}{paused}")
            return 0

        if args.seat_action == "create":
            slug = args.slug or slugify(args.name)
            if db.query(AgentSeat).filter(AgentSeat.slug == slug).first():
                print(f"Error: seat '{slug}' already exists.", file=sys.stderr)
                return 1
            ws_list = [w.strip() for w in (args.workspaces or "").split(",") if w.strip()] or None
            seat = AgentSeat(
                id=slug,
                slug=slug,
                name=args.name.strip(),
                role=args.role.strip(),
                can_raise_gates=not args.no_gates,
                can_manage_epics=args.chief,
                allowed_workspaces_json=encode_allowed_workspaces(ws_list),
                runtime_kind=args.runtime,
                external_agent_id=args.external_id,
            )
            db.add(seat)
            db.commit()
            print(f"Created seat: {seat.slug}")
            if args.mint_token:
                tok = mint_seat_token(db, seat)
                print(f"MCP token (shown once): {tok}")
            return 0

        if args.seat_action == "token-mint":
            seat = resolve_seat(db, args.ref)
            if not seat:
                print(f"Error: seat '{args.ref}' not found.", file=sys.stderr)
                return 1
            tok = mint_seat_token(db, seat)
            print(tok)
            return 0

        if args.seat_action == "token-revoke":
            seat = resolve_seat(db, args.ref)
            if not seat:
                print(f"Error: seat '{args.ref}' not found.", file=sys.stderr)
                return 1
            revoke_seat_token(db, seat)
            print(f"Revoked token for {seat.slug}.")
            return 0

    return 1


def _cmd_key(args: argparse.Namespace) -> int:
    _set_config_env(args.config)
    from rework.auth import mint_operator_key
    from rework.db import SessionLocal, upgrade_database
    from rework.models import OperatorKey, utcnow

    upgrade_database()
    with SessionLocal() as db:
        if args.key_action == "list":
            rows = db.query(OperatorKey).order_by(OperatorKey.created_at.desc()).all()
            for k in rows:
                status = "revoked" if k.revoked_at else "active"
                print(f"{k.id}  {k.key_prefix:<14}  {k.name:<24}  {status}")
            return 0

        if args.key_action == "create":
            key, raw = mint_operator_key(db, args.name)
            print(f"Operator API key '{key.name}' (shown once): {raw}")
            return 0

        if args.key_action == "revoke":
            key = db.get(OperatorKey, args.key_id)
            if not key:
                print(f"Error: key '{args.key_id}' not found.", file=sys.stderr)
                return 1
            key.revoked_at = utcnow()
            db.commit()
            print(f"Revoked operator key {key.id}.")
            return 0

    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rework", description="reWORK CLI")
    parser.add_argument("--version", action="version", version=f"rework {__version__}")
    parser.add_argument("--config", default=None, help="Path to rework.toml")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the reWORK server")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--mcp-port", type=int, default=None)
    p_serve.set_defaults(func=_cmd_serve)

    p_init = sub.add_parser("init", help="Initialize database, owner profile, and password")
    p_init.add_argument("--owner-name", default=None)
    p_init.add_argument("--password", default=None)
    p_init.add_argument("--workspace-name", default=None)
    p_init.add_argument("--workspace-key", default=None)
    p_init.set_defaults(func=_cmd_init)

    p_db = sub.add_parser("db", help="Database commands")
    db_sub = p_db.add_subparsers(dest="db_action", required=True)
    p_up = db_sub.add_parser("upgrade", help="Run Alembic migrations to head")
    p_up.add_argument("--database-url", default=None)
    p_up.set_defaults(func=_cmd_db_upgrade)

    p_seat = sub.add_parser("seat", help="Manage agent seats and MCP tokens")
    seat_sub = p_seat.add_subparsers(dest="seat_action", required=True)
    seat_sub.add_parser("list", help="List agent seats").set_defaults(func=_cmd_seat)

    p_sc = seat_sub.add_parser("create", help="Create an agent seat")
    p_sc.add_argument("name")
    p_sc.add_argument("--slug", default=None)
    p_sc.add_argument("--role", default="")
    p_sc.add_argument("--runtime", default="none")
    p_sc.add_argument("--external-id", default=None)
    p_sc.add_argument("--chief", action="store_true")
    p_sc.add_argument("--no-gates", action="store_true")
    p_sc.add_argument("--workspaces", default=None, help="Comma-separated allowed workspace IDs (fenced pool seat)")
    p_sc.add_argument("--mint-token", action="store_true")
    p_sc.set_defaults(func=_cmd_seat)

    p_sm = seat_sub.add_parser("token-mint", help="Mint or rotate an agent seat MCP token")
    p_sm.add_argument("ref", help="Seat ID, slug, or name")
    p_sm.set_defaults(func=_cmd_seat)

    p_sr = seat_sub.add_parser("token-revoke", help="Revoke an agent seat MCP token")
    p_sr.add_argument("ref", help="Seat ID, slug, or name")
    p_sr.set_defaults(func=_cmd_seat)

    p_key = sub.add_parser("key", help="Manage operator API keys")
    key_sub = p_key.add_subparsers(dest="key_action", required=True)
    key_sub.add_parser("list", help="List operator API keys").set_defaults(func=_cmd_key)
    p_kc = key_sub.add_parser("create", help="Create an operator API key")
    p_kc.add_argument("name")
    p_kc.set_defaults(func=_cmd_key)
    p_kr = key_sub.add_parser("revoke", help="Revoke an operator API key")
    p_kr.add_argument("key_id")
    p_kr.set_defaults(func=_cmd_key)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

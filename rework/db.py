from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from rework.config import PACKAGE_DIR, settings


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str) -> Engine:
    connect_args: dict = {}
    engine_kwargs: dict = {"future": True}
    if database_url.startswith("sqlite:///"):
        raw_path = database_url.removeprefix("sqlite:///")
        if raw_path != ":memory:":
            db_path = Path(raw_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            # NullPool prevents FD buildup on long-lived single-file SQLite daemons.
            engine_kwargs["poolclass"] = NullPool
        connect_args = {"check_same_thread": False, "timeout": 30}
    eng = create_engine(database_url, connect_args=connect_args, **engine_kwargs)
    if database_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return eng


def upgrade_database(target_engine: Engine | None = None, database_url: str | None = None) -> None:
    """Run Alembic migrations to head, auto-adopting legacy unversioned v0.2 SQLite DBs."""
    url = database_url or (str(target_engine.url) if target_engine is not None else settings.database_url)
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option("script_location", str(PACKAGE_DIR / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", url)

    eng = target_engine or make_engine(url)
    dispose_after = target_engine is None
    try:
        is_sqlite = url.startswith("sqlite")
        with eng.begin() as conn:
            if is_sqlite:
                # SQLite table-rebuilding migrations would fire ON DELETE CASCADE if foreign_keys stay ON.
                conn.execute(text("PRAGMA foreign_keys=OFF"))
            insp = inspect(conn)
            tables = set(insp.get_table_names())
            alembic_cfg.attributes["connection"] = conn
            if "workspaces" in tables and "alembic_version" not in tables:
                command.stamp(alembic_cfg, "0001_baseline")
            command.upgrade(alembic_cfg, "head")
            if is_sqlite:
                conn.execute(text("PRAGMA foreign_keys=ON"))
    finally:
        if dispose_after:
            eng.dispose()


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from rework.config import Settings
from rework.db import get_db, make_engine, upgrade_database
from rework.events import EventBroker
from rework.main import app, get_broker, get_registry, get_settings, get_webhooks
from rework.runtime.registry import RuntimeRegistry
from rework.webhooks import WebhookDispatcher


def make_test_env(tmp_path: Path, **setting_overrides):
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    eng = make_engine(db_url)
    upgrade_database(target_engine=eng, database_url=db_url)
    SessionTesting = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    cfg = Settings(
        database_url=db_url,
        auto_migrate=False,
        auth_mode=setting_overrides.pop("auth_mode", "none"),
        runtimes="",
        **setting_overrides,
    )
    registry = RuntimeRegistry()
    broker = EventBroker()
    webhooks = WebhookDispatcher(SessionTesting)

    def _override_db() -> Generator[Session, None, None]:
        db = SessionTesting()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_registry] = lambda: registry
    app.dependency_overrides[get_broker] = lambda: broker
    app.dependency_overrides[get_webhooks] = lambda: webhooks
    app.state.settings = cfg
    app.state.session_factory = SessionTesting
    app.state.registry = registry
    app.state.broker = broker
    app.state.webhooks = webhooks
    return eng, SessionTesting, cfg, registry, broker, webhooks


@pytest.fixture()
def env(tmp_path: Path):
    eng, SessionTesting, cfg, registry, broker, webhooks = make_test_env(tmp_path, auth_mode="none")
    with TestClient(app) as client:
        yield {
            "client": client,
            "session_factory": SessionTesting,
            "engine": eng,
            "cfg": cfg,
            "registry": registry,
            "broker": broker,
            "webhooks": webhooks,
        }
    app.dependency_overrides.clear()
    eng.dispose()

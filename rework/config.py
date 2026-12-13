from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = Path.cwd() / "data"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _load_toml_defaults() -> dict[str, Any]:
    cfg_path = os.getenv("REWORK_CONFIG")
    candidates = [Path(cfg_path)] if cfg_path else [Path.cwd() / "rework.toml"]
    for candidate in candidates:
        if candidate.is_file():
            with candidate.open("rb") as fh:
                raw = tomllib.load(fh)
            flat: dict[str, Any] = {}
            for section_key, section_val in raw.items():
                if isinstance(section_val, dict):
                    for k, v in section_val.items():
                        flat[f"{section_key}_{k}"] = v
                else:
                    flat[section_key] = section_val
            return flat
    return {}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REWORK_", extra="ignore")

    database_url: str = f"sqlite:///{DEFAULT_DATA_DIR / 'rework.db'}"
    auto_migrate: bool = True

    host: str = "127.0.0.1"
    port: int = 8788
    mcp_port: int = 0

    auth_mode: Literal["password", "proxy", "none"] = "password"
    allow_insecure_remote: bool = False
    admin_password: str | None = None
    session_cookie_name: str = "rework_session"
    session_max_age_days: int = 30
    session_secure_cookie: bool = False

    proxy_header: str = "Remote-User"
    proxy_name_header: str = ""
    proxy_allowed_users: str = ""
    trusted_proxies: str = "127.0.0.1,::1"

    cors_origins: str = ""
    public_url: str = ""
    owner_name: str = "Owner"

    # Comma-separated enabled runtime adapter kinds (empty = pure MCP + Webhooks)
    runtimes: str = ""
    omb_hub_url: str = "http://127.0.0.1:8799"
    omb_excluded_bots: str = ""
    omb_model_labels: str = ""

    stale_days: int = 10
    today_window_hours: int = 24
    heartbeat_stale_seconds: int = 300
    frontend_dist: str = str(PACKAGE_DIR / "static")
    webhook_timeout_seconds: float = 8.0
    webhook_max_attempts: int = 3

    @classmethod
    def load(cls) -> Settings:
        toml_vals = _load_toml_defaults()
        # Env vars take precedence over TOML defaults
        init_kwargs: dict[str, Any] = {}
        for field_name in cls.model_fields:
            env_name = f"REWORK_{field_name.upper()}"
            if env_name in os.environ:
                continue
            if field_name in toml_vals:
                val = toml_vals[field_name]
                if isinstance(val, list):
                    val = ",".join(str(x) for x in val)
                elif isinstance(val, dict):
                    val = ",".join(f"{k}={v}" for k, v in val.items())
                init_kwargs[field_name] = val
        return cls(**init_kwargs)

    @property
    def enabled_runtimes(self) -> list[str]:
        return [k.strip().lower() for k in self.runtimes.split(",") if k.strip()]

    @property
    def omb_excluded_bot_names(self) -> set[str]:
        return {n.strip().lower() for n in self.omb_excluded_bots.split(",") if n.strip()}

    @property
    def omb_model_label_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for part in self.omb_model_labels.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() and v.strip():
                    out[k.strip().lower()] = v.strip()
        return out

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_proxy_set(self) -> set[str]:
        return {p.strip() for p in self.trusted_proxies.split(",") if p.strip()}

    @property
    def proxy_allowed_user_set(self) -> set[str]:
        return {u.strip().lower() for u in self.proxy_allowed_users.split(",") if u.strip()}

    def validate_startup(self) -> None:
        if self.auth_mode == "none" and self.host not in LOOPBACK_HOSTS and not self.allow_insecure_remote:
            raise RuntimeError(
                "REWORK_AUTH_MODE=none refuses to bind off loopback. "
                "Use REWORK_AUTH_MODE=password or proxy, or set REWORK_ALLOW_INSECURE_REMOTE=1."
            )


settings = Settings.load()

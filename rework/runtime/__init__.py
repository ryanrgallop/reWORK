from __future__ import annotations

import logging
from importlib.metadata import entry_points

from rework.config import Settings, settings as default_settings
from rework.runtime.openmausbot import OMBAdapter
from rework.runtime.registry import RuntimeRegistry

logger = logging.getLogger("rework.runtime")


def build_runtime_registry(cfg: Settings = default_settings) -> RuntimeRegistry:
    registry = RuntimeRegistry()
    enabled = set(cfg.enabled_runtimes)

    if "omb" in enabled or "openmausbot" in enabled:
        registry.register(
            OMBAdapter(
                hub_url=cfg.omb_hub_url,
                excluded_names=cfg.omb_excluded_bot_names,
                model_labels=cfg.omb_model_label_map,
            )
        )

    for ep in entry_points(group="rework.adapters"):
        if ep.name.lower() in enabled:
            try:
                factory = ep.load()
                adapter = factory(cfg)
                registry.register(adapter)
            except Exception:
                logger.exception("Failed to load runtime adapter entry point %s", ep.name)

    return registry

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.services.plugins.plugin_installation_manager import (
    perform_background_plugin_installations,
    set_needs_refresh,
)
from app.utils.plugins.marketplace_manager import clear_marketplaces_cache, register_seed_marketplaces
from app.utils.plugins.plugin_loader import clear_plugin_cache
from app.utils.plugins.refresh import SetAppState
from app.utils.settings.settings import SettingsLocations

logger = logging.getLogger("TDDOrchestrator.Plugins")


async def perform_startup_checks(
    set_app_state: SetAppState, locations: SettingsLocations, *, trust_accepted: bool,
    refresh: Callable[[], Awaitable[Any]] | None = None,
) -> None:
    logger.debug("performStartupChecks called")
    if not trust_accepted:
        logger.debug("Trust not accepted for current directory - skipping plugin installations")
        return
    try:
        logger.debug("Starting background plugin installations")
        if await register_seed_marketplaces():
            clear_marketplaces_cache()
            clear_plugin_cache("performStartupChecks: seed marketplaces changed")
            set_needs_refresh(set_app_state)
        await perform_background_plugin_installations(set_app_state, locations, refresh)
    except Exception as exc:
        logger.debug("Error initiating background plugin installations: %s", exc)


__all__ = ["perform_startup_checks"]

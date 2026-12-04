from __future__ import annotations

import asyncio
import logging

from app.utils.plugins.plugin_autoupdate import (
    auto_update_marketplaces_and_plugins_in_background,
)
from app.utils.settings.settings import SettingsLocations

logger = logging.getLogger("TDDOrchestrator.Plugins")


def start_background_housekeeping(locations: SettingsLocations) -> asyncio.Task[None]:
    return auto_update_marketplaces_and_plugins_in_background(locations)


__all__ = ["start_background_housekeeping"]

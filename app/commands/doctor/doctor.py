from __future__ import annotations

import os
from collections.abc import Mapping
from typing import TYPE_CHECKING

from app.components.design_system.dialog import DialogIO

if TYPE_CHECKING:
    from app.screens.doctor import DoctorContext

DESCRIPTION = "Diagnose and verify your TDDAgents installation and settings"
DISABLE_DOCTOR_COMMAND_ENV = "DISABLE_DOCTOR_COMMAND"


def is_enabled(environ: Mapping[str, str] | None = None) -> bool:
    from app.utils.tddagentsmd import is_env_truthy

    return not is_env_truthy((os.environ if environ is None else environ).get(DISABLE_DOCTOR_COMMAND_ENV))


async def call(io: DialogIO, context: DoctorContext) -> str:
    from app.screens.doctor import doctor

    return await doctor(io, context)


__all__ = ["DESCRIPTION", "DISABLE_DOCTOR_COMMAND_ENV", "call", "is_enabled"]

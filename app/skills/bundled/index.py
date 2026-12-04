from __future__ import annotations

from app.skills.bundled.update_config import update_config_skill
from app.skills.bundled_skills import get_bundled_skills, register_bundled_skill
from app.tdd.project_config_skill import tdd_project_config_skill


def init_bundled_skills() -> None:
    registered = {definition.name for definition in get_bundled_skills()}
    for definition in (update_config_skill(), tdd_project_config_skill()):
        if definition.name not in registered:
            register_bundled_skill(definition)


__all__ = ["init_bundled_skills"]

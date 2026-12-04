from __future__ import annotations

import os
import posixpath

from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.phase_permissions import BACK_TO_RED, NO_PROJECT_CONFIG, classify_path
from app.tdd.project_config import TestFileRules
from app.utils.bash.commands import extract_output_redirections, split_command

DEV_NULL = "/dev/null"


def redirect_targets(command: str) -> tuple[tuple[str, ...], bool]:
    extraction = extract_output_redirections(command)
    targets = tuple(
        redirection.target
        for redirection in extraction.redirections
        if redirection.target != DEV_NULL
    )
    return targets, extraction.has_dangerous_redirection


def shell_directory(root: str | None, cwd_offset: str | None) -> str | None:
    if root is None:
        return None
    return posixpath.normpath(posixpath.join(root, cwd_offset or "."))


def changes_directory(command: str, cwd: str | None) -> bool:
    from app.tools.bash_tool.bash_permissions import is_normalized_cd_command

    own = f"cd {cwd}" if cwd is not None else None
    return any(is_normalized_cd_command(sub) for sub in split_command(command) if sub != own)


def check_bash_tdd_phase(command: str, ledger: PhaseLedger, cwd_offset: str | None = None, *,
                         rules: TestFileRules | None, root: str | None = None) -> tuple[bool, str]:
    targets, dangerous = redirect_targets(command)
    if not targets and not dangerous:
        return True, ""
    if rules is None:
        return False, f"TDD phase {ledger.phase} denies this command's redirection: {NO_PROJECT_CONFIG}"
    if changes_directory(command, shell_directory(root, cwd_offset)):
        targets = tuple(t for t in targets if os.path.isabs(t))
    elif cwd_offset is not None:
        targets = tuple(t if os.path.isabs(t) or t.startswith("~")
                        else posixpath.normpath(posixpath.join(cwd_offset, t)) for t in targets)
    kinds = {target: classify_path(target, rules, root) for target in targets}

    if ledger.phase == TddPhase.RED:
        for target in targets:
            if kinds[target] == "production":
                return (
                    False,
                    (f"TDD phase RED denies writing to production file '{target}' through a "
                     "shell redirection. Only test files may be written before this "
                     "sub-requirement's tests are written and run."),
                )
    elif ledger.phase == TddPhase.GREEN:
        for target in targets:
            if kinds[target] == "test":
                return (
                    False,
                    (f"TDD phase {ledger.phase} denies modifying test file '{target}' through "
                     "a shell redirection. The tests are what pins the behaviour being "
                     f"implemented; they can be improved in REFACTOR. {BACK_TO_RED}"),
                )

    return True, ""


__all__ = ["DEV_NULL", "check_bash_tdd_phase", "redirect_targets"]

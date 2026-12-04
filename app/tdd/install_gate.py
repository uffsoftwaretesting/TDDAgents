from __future__ import annotations

import itertools
import os
import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.schemas.hooks import CallbackHook, HookMatcher
from app.tools.bash_tool.bash_permissions import (
    BASH_TOOL_NAME,
    is_normalized_cd_command,
    strip_all_leading_env_vars,
    strip_safe_wrappers,
    validate_output_redirections,
)
from app.tools.bash_tool.path_validation import (
    COMMAND_OPERATION_TYPE,
    COMMAND_VALIDATOR,
    parse_command_arguments,
    validate_single_path_command,
)
from app.tools.bash_tool.sed_validation import sed_command_is_allowed_by_allowlist
from app.types.permissions import PermissionBehavior, PermissionMode, PermissionResult, ToolPermissionContext
from app.utils.bash.commands import extract_output_redirections, get_pipe_segments, split_command

INSTALL_GATE_TIMEOUT = 1

REASON_SUFFIX = "this changes the machine outside the project"

SHELLS = frozenset({"sh", "bash", "zsh", "fish", "csh", "tcsh", "ksh", "dash"})
RUNNERS = frozenset({"env", "xargs", "command", "exec", "builtin", "setsid", "ionice", "chronic"})
ELEVATORS = frozenset({"sudo", "su", "doas", "pkexec"})

EXTRACTORS = frozenset({"tar", "bsdtar", "unzip", "7z", "7za", "gunzip", "gzip", "xz", "unxz", "bunzip2",
                        "zstd", "cpio", "unar"})

DOWNLOADERS = frozenset({"curl", "wget", "fetch"})

_INSTALL_VERBS = frozenset({"install", "add", "upgrade", "dist-upgrade", "full-upgrade", "reinstall", "i"})


def _verbs(args: Sequence[str]) -> list[str]:
    return [arg for arg in args if not arg.startswith("-")]


def _has_flag(args: Sequence[str], *flags: str) -> bool:
    return any(arg in flags or any(arg.startswith(f"{flag}=") for flag in flags if flag.startswith("--"))
               for arg in args)


def _system_package_manager(args: Sequence[str]) -> bool:
    return any(verb in _INSTALL_VERBS for verb in _verbs(args))


def _pacman(args: Sequence[str]) -> bool:
    return any(arg.startswith(("-S", "-U")) and not arg.startswith(("-Ss", "-Si", "-Sl", "-Q")) for arg in args)


def _node_manager(args: Sequence[str]) -> bool:
    verbs = _verbs(args)
    if verbs[:1] == ["global"]:
        return True
    is_global = _has_flag(args, "-g", "--global", "--location=global")
    return is_global and any(verb in _INSTALL_VERBS | {"update"} for verb in verbs)


def _pip(args: Sequence[str]) -> bool:
    return bool(_verbs(args)[:1] == ["install"] and _has_flag(args, "--user", "--break-system-packages"))


def _first_verb_in(*verbs: str) -> Callable[[Sequence[str]], bool]:
    return lambda args: bool(_verbs(args)[:1]) and _verbs(args)[0] in verbs


def _verb_pair(first: str, *seconds: str) -> Callable[[Sequence[str]], bool]:
    return lambda args: len(_verbs(args)) >= 2 and _verbs(args)[0] == first and _verbs(args)[1] in seconds


def _dotnet(args: Sequence[str]) -> bool:
    return _verb_pair("tool", "install", "update")(args) and _has_flag(args, "-g", "--global")


def _composer(args: Sequence[str]) -> bool:
    return _verbs(args)[:1] == ["global"]


def _any_args(_args: Sequence[str]) -> bool:
    return True


INSTALL_MANAGERS: dict[str, tuple[str, Callable[[Sequence[str]], bool]]] = {
    "apt": ("apt", _system_package_manager), "apt-get": ("apt", _system_package_manager),
    "aptitude": ("apt", _system_package_manager), "dnf": ("dnf", _system_package_manager),
    "yum": ("yum", _system_package_manager), "zypper": ("zypper", _system_package_manager),
    "apk": ("apk", _first_verb_in("add", "upgrade")), "pacman": ("pacman", _pacman),
    "emerge": ("emerge", _any_args), "snap": ("snap", _first_verb_in("install", "refresh")),
    "flatpak": ("flatpak", _first_verb_in("install", "update")),
    "brew": ("brew", _first_verb_in("install", "reinstall", "upgrade")),
    "winget": ("winget", _first_verb_in("install", "upgrade")),
    "choco": ("choco", _first_verb_in("install", "upgrade")), "scoop": ("scoop", _first_verb_in("install")),
    "npm": ("npm (global)", _node_manager), "pnpm": ("pnpm (global)", _node_manager),
    "yarn": ("yarn (global)", _node_manager), "bun": ("bun (global)", _node_manager),
    "pip": ("pip (outside a virtual environment)", _pip), "pip3": ("pip (outside a virtual environment)", _pip),
    "pipx": ("pipx", _first_verb_in("install", "upgrade", "inject", "upgrade-all", "reinstall")),
    "uv": ("uv", lambda args: _verb_pair("python", "install")(args) or _verb_pair("tool", "install")(args)),
    "cargo": ("cargo", _first_verb_in("install")), "go": ("go", _first_verb_in("install")),
    "gem": ("gem", _first_verb_in("install", "update")), "composer": ("composer (global)", _composer),
    "dotnet": ("dotnet (global tool)", _dotnet),
    "nvm": ("nvm", _first_verb_in("install")), "fnm": ("fnm", _first_verb_in("install")),
    "n": ("n", _first_verb_in("install", "lts", "latest", "stable")),
    "pyenv": ("pyenv", _first_verb_in("install")), "rbenv": ("rbenv", _first_verb_in("install")),
    "jenv": ("jenv", _first_verb_in("add")), "asdf": ("asdf", _first_verb_in("install", "plugin")),
    "mise": ("mise", _first_verb_in("install", "use")), "rtx": ("rtx", _first_verb_in("install", "use")),
    "sdk": ("sdkman", _first_verb_in("install", "update", "upgrade")),
    "rustup": ("rustup", lambda args: _first_verb_in("install", "update", "default")(args)
               or _verb_pair("toolchain", "install", "add")(args)
               or _verb_pair("component", "add")(args) or _verb_pair("target", "add")(args)),
}


_NEW_LINE_PLACEHOLDER = re.compile(r"__NEW_LINE_[0-9a-f]+__")


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _name(token: str) -> str:
    return os.path.basename(token)


def _skip_runner_options(runner: str, args: list[str]) -> list[str]:
    index = 0
    while index < len(args):
        arg = args[index]
        if runner == "env" and ("=" in arg and not arg.startswith("-")):
            index += 1
        elif arg.startswith("-") and arg != "--":
            index += 1
            if arg in ("-u", "-C", "-S", "-I", "-n", "-P", "-L", "-d", "-E") and index < len(args):
                index += 1
        elif arg == "--":
            index += 1
            break
        else:
            break
    return args[index:]


_PYTHON = re.compile(r"python(?:\d+(?:\.\d+)*)?")


def _classify_tokens(tokens: list[str], depth: int, cwd: str | None) -> str | None:
    if not tokens or depth > 8:
        return None
    name = _name(tokens[0])
    args = tokens[1:]
    if name in ELEVATORS:
        return f"runs with elevated privileges ({name})"
    if name in SHELLS:
        if "-c" in args or any(arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:] for arg in args):
            at = next((i for i, arg in enumerate(args) if arg == "-c" or (
                arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:])), None)
            if at is not None and at + 1 < len(args):
                return classify_install(args[at + 1], depth + 1, cwd=cwd)
        return None
    if name in RUNNERS:
        return _classify_tokens(_skip_runner_options(name, args), depth + 1, cwd)
    if _PYTHON.fullmatch(name) and args[:2] == ["-m", "pip"]:
        label, installs = INSTALL_MANAGERS["pip"]
        return f"installs software with {label}" if installs(args[2:]) else None
    manager = INSTALL_MANAGERS.get(name)
    if manager is not None and manager[1](args):
        return f"installs software with {manager[0]}"
    return None


_PROJECT_WRITES = ToolPermissionContext(mode=PermissionMode.ACCEPT_EDITS)

SHELL_EXPANSION_REASON = "Shell expansion syntax in paths requires manual approval"


def _verdict(result: PermissionResult) -> str | None:
    if result.behavior not in (PermissionBehavior.ASK, PermissionBehavior.DENY):
        return None
    reason = result.decision_reason or {}
    if reason.get("type") == "safetyCheck":
        return None
    text = reason.get("reason") if reason.get("type") == "other" else None
    return str(text) if text else result.message


def _path_verdict(command: str, cwd: str) -> str | None:
    subcommands = [s for s in split_command(command) if s.strip() != f"cd {cwd}"]
    compound_has_cd = any(is_normalized_cd_command(s) for s in subcommands)
    extraction = extract_output_redirections(command)
    if extraction.has_dangerous_redirection:
        return SHELL_EXPANSION_REASON
    found = _verdict(validate_output_redirections(extraction.redirections, cwd, _PROJECT_WRITES, compound_has_cd))
    if found is not None:
        return found
    for subcommand in subcommands:
        stripped = strip_safe_wrappers(subcommand)
        args = parse_command_arguments(stripped)
        if not args or COMMAND_OPERATION_TYPE.get(args[0]) not in ("write", "create"):
            continue
        if args[0] == "sed" and sed_command_is_allowed_by_allowlist(stripped):
            continue
        validator = COMMAND_VALIDATOR.get(args[0])
        if validator is not None and not validator(args[1:]):
            continue
        found = _verdict(validate_single_path_command(subcommand, cwd, _PROJECT_WRITES, compound_has_cd))
        if found is not None:
            return found
    return None


def _words(subcommand: str) -> list[str]:
    return _tokens(strip_safe_wrappers(strip_all_leading_env_vars(_NEW_LINE_PLACEHOLDER.sub(" ", subcommand).strip())))


def _piped_program(words: list[str]) -> str | None:
    while words:
        name = _name(words[0])
        if name in ELEVATORS or name == "busybox":
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[1:]
        elif name in RUNNERS:
            words = _skip_runner_options(name, words[1:])
        else:
            return name
    return None


def _download_pipe(command: str) -> str | None:
    segments = get_pipe_segments(command)
    for left, right in itertools.pairwise(segments):
        left_subcommands, right_subcommands = split_command(left), split_command(right)
        if not left_subcommands or not right_subcommands:
            continue
        downloader = _words(left_subcommands[-1])
        if not downloader or _name(downloader[0]) not in DOWNLOADERS:
            continue
        program = _piped_program(_words(right_subcommands[0]))
        if program in SHELLS:
            return "pipes a download into a shell (curl | sh)"
        if program in EXTRACTORS:
            return f"unpacks a download (curl | {program})"
    return None


def classify_install(command: str, depth: int = 0, *, cwd: str | None = None) -> str | None:
    if not isinstance(command, str) or not command.strip() or depth > 8:
        return None
    found = _download_pipe(command)
    if found is not None:
        return found
    for subcommand in split_command(command):
        found = _classify_tokens(_words(subcommand), depth, cwd)
        if found is not None:
            return found
    return _path_verdict(command, cwd) if cwd is not None else None


def install_gate_reason(command: str, cwd: str | None) -> str | None:
    own = classify_install(command)
    if own is not None:
        return f"{own}: {REASON_SUFFIX}"
    return classify_install(command, cwd=cwd) if cwd is not None else None


async def install_gate_callback(
    hook_input: Mapping[str, Any], tool_use_id: str | None = None, signal: Any = None,
) -> dict[str, Any]:
    tool_input = hook_input.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, Mapping) else None
    cwd = hook_input.get("cwd")
    reason = install_gate_reason(command, cwd if isinstance(cwd, str) and cwd else None) \
        if isinstance(command, str) else None
    if reason is None:
        return {}
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": reason,
    }}


INSTALL_GATE_HOOKS: dict[str, tuple[HookMatcher, ...]] = {
    "PreToolUse": (HookMatcher(
        matcher=BASH_TOOL_NAME,
        hooks=(CallbackHook(callback=install_gate_callback, timeout=INSTALL_GATE_TIMEOUT, internal=True),),
    ),),
}


__all__ = ["INSTALL_GATE_HOOKS", "INSTALL_MANAGERS", "classify_install", "install_gate_callback", "install_gate_reason"]

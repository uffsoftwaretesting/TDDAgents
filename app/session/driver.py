from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.cli.print import DevelopmentOutcome

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SessionOptions:
    headless: bool = False
    permission_mode: str | None = None
    settings_path: str | None = None
    dangerously_skip_permissions: bool = False
    verbose: bool = False
    headless_options: Any = None
    system_prompt: str | None = None
    append_system_prompt: str | None = None
    thinking: str | None = None
    max_thinking_tokens: int | None = None
    agents: Any = None


def derive_thread_id(initial_input: str) -> str:
    return "tdd-" + hashlib.sha1(f"session::{initial_input}".encode()).hexdigest()[:16]


def fresh_thread_id() -> str:
    return "tdd-" + uuid.uuid4().hex[:16]


def session_exists(thread_id: str, workspace: Any) -> bool:
    from app.cli.print import project_root_of, session_run_id
    from app.utils.session_storage import TranscriptStore

    cwd = str(getattr(workspace, "root", None) or project_root_of(workspace, None))
    return TranscriptStore(session_run_id(thread_id), cwd).path.exists()


def development_run_options(options: SessionOptions) -> dict[str, Any]:
    return {
        "permission_mode": options.permission_mode,
        "settings_path": options.settings_path,
        "dangerously_skip_permissions": options.dangerously_skip_permissions,
        "custom_system_prompt": options.system_prompt,
        "append_system_prompt": options.append_system_prompt,
        "thinking": options.thinking,
        "max_thinking_tokens": options.max_thinking_tokens,
        "agents": options.agents,
    }


def develop_headless(
    thread_id: str, request: str | None, workspace: Any, options: SessionOptions,
    *, prompt: str | None = None, **run_options: Any,
) -> DevelopmentOutcome:
    from app.cli.print import run_headless
    from app.utils.run_sync import run_sync

    return run_sync(run_headless(thread_id, request, workspace=workspace, prompt=prompt,
                                 options=options.headless_options,
                                 **{**development_run_options(options), **run_options}))


def rewind_files_headless(
    thread_id: str, user_message_id: str, workspace: Any, options: SessionOptions,
    write_out: Callable[[str], Any] | None = None,
) -> int:
    import sys

    from app.cli.print import run_rewind_files
    from app.utils.run_sync import run_sync

    return run_sync(run_rewind_files(thread_id, user_message_id, workspace=workspace,
                                     write_out=write_out or sys.stdout.write,
                                     write_err=sys.stderr.write, **development_run_options(options)))


def develop_interactive(
    thread_id: str, request: str | None, workspace: Any, options: SessionOptions,
    *, io_factory: Callable[[Callable[[], None]], Any] | None = None, prompt: str | None = None,
    **run_options: Any,
) -> DevelopmentOutcome:
    from app.utils.run_sync import run_sync

    return run_sync(_develop_interactive(thread_id, request, workspace, options, io_factory, prompt, run_options))


async def _develop_interactive(
    thread_id: str, request: str | None, workspace: Any, options: SessionOptions,
    io_factory: Callable[[Callable[[], None]], Any] | None, prompt: str | None, run_options: dict[str, Any],
) -> DevelopmentOutcome:
    from app.cli.print import open_session_run, outcome_of, project_root_of, session_run_id
    from app.components.trust_dialog.trust_dialog import show_trust_dialog
    from app.hooks.use_can_use_tool import (
        PermissionAnswer,
        PermissionPrompt,
        build_interactive_can_use_tool,
    )
    from app.screens.repl import Repl
    from app.tdd.plan import TddPlan

    if io_factory is None:
        from app.bootstrap.state import get_original_cwd
        from app.history import PromptHistory
        from app.screens.terminal_io import TerminalIO

        prompt_history = PromptHistory(get_original_cwd(workspace), thread_id)

        def io_factory(on_interrupt: Callable[[], None]) -> Any:
            return TerminalIO(on_interrupt, prompt_history)
    holder: dict[str, Repl] = {}

    async def ask(permission: PermissionPrompt) -> PermissionAnswer:
        return await holder["repl"].ask_permission(permission)

    async def ask_questions(questions: tuple[dict[str, Any], ...]) -> dict[str, str] | None:
        return await holder["repl"].ask_questions(questions)

    async def ask_sandbox(host_pattern: Mapping[str, Any]) -> bool:
        repl = holder.get("repl")
        return await repl.ask_sandbox_permission(host_pattern) if repl is not None else False

    opts = {**development_run_options(options), **run_options}
    escape = asyncio.Event()

    def on_interrupt() -> None:
        if "repl" in holder:
            holder["repl"].interrupt()
        else:
            escape.set()

    io = io_factory(on_interrupt)
    with io:
        project = project_root_of(workspace, opts.get("project_root"))
        await show_trust_dialog(io, project, escape)
        from app.interactive_helpers import (
            launch_invalid_settings_dialog,
            setup_settings_locations,
            show_mcpjson_server_approvals,
        )

        locations = setup_settings_locations(project, home=opts.get("home"), managed_dir=opts.get("managed_dir"),
                                             settings_path=opts.get("settings_path"))
        await show_mcpjson_server_approvals(io, escape, locations)
        await launch_invalid_settings_dialog(io, escape, locations)
        async with open_session_run(run_id=session_run_id(thread_id), plan=TddPlan(), workspace=workspace,
                                    planning=True, can_use_tool=build_interactive_can_use_tool(ask, ask_questions),
                                    sandbox_ask_callback=ask_sandbox, **opts) as run:
            repl = Repl(run, io, verbose=options.verbose)
            holder["repl"] = repl
            start_plugin_checks(run)
            terminal = await repl.run_session(request, prompt)
            return outcome_of(run, terminal, first_request=repl.first_request)


def start_plugin_checks(run: Any) -> None:
    from app.utils.config import check_has_trust_dialog_accepted
    from app.utils.plugins.perform_startup_checks import perform_startup_checks

    locations = run.mcp.settings_locations()
    project = locations.project_root
    task = asyncio.ensure_future(perform_startup_checks(
        run.store.update, locations, trust_accepted=check_has_trust_dialog_accepted(project),
        refresh=run.refresh_plugins))
    _STARTUP_CHECKS.add(task)
    task.add_done_callback(_STARTUP_CHECKS.discard)


_STARTUP_CHECKS: set[asyncio.Future[None]] = set()


__all__ = [
    "SessionOptions",
    "derive_thread_id",
    "develop_headless",
    "develop_interactive",
    "development_run_options",
    "fresh_thread_id",
    "rewind_files_headless",
    "session_exists",
    "start_plugin_checks",
]

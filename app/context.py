from __future__ import annotations

import datetime
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from app.constants.system_prompt_sections import (
    SYSTEM_PROMPT_DYNAMIC_BOUNDARY,
    DANGEROUS_uncachedSystemPromptSection,
    PromptSectionCache,
    SystemPromptSection,
    systemPromptSection,
)
from app.tdd.prompt_vars import TDD_PROMPT_VARS
from app.utils.tddagentsmd import get_claude_mds, get_memory_files, is_env_truthy
from app.utils.frontmatter_parser import render_prompt
from app.utils.messages import Message

MAX_STATUS_CHARS = 2000

STATIC_SECTION_FILES: tuple[tuple[str, str], ...] = (
    ("intro", "identity.md"),
    ("system", "system.md"),
    ("doing_tasks", "doing-tasks.md"),
    ("actions", "actions-with-care.md"),
    ("using_your_tools", "tools.md"),
    ("tone_and_style", "tone.md"),
    ("output_efficiency", "output-efficiency.md"),
    ("tdd_contract", "tdd-contract.md"),
)

USER_CONTEXT_PREAMBLE = "As you answer the user's questions, you can use the following context:"
USER_CONTEXT_FOOTER = (
    "IMPORTANT: this context may or may not be relevant to your tasks. You should not respond "
    "to this context unless it is highly relevant to your task."
)


def get_base_prompts_dir() -> Path:
    return Path(__file__).resolve().parents[0] / "prompts"


def read_system_prompt_file(name: str) -> str:
    path = get_base_prompts_dir() / "system" / name
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def _run(ws: Any, cmd: str) -> tuple[int, str]:
    try:
        res = ws.execute(cmd)
    except Exception:
        return 1, ""
    return int(res.exit_code), str(res.stdout).strip()


def is_git_repo(ws: Any) -> bool:
    code, out = _run(ws, "git rev-parse --is-inside-work-tree")
    return code == 0 and out == "true"


def prepend_bullets(items: Sequence[str | Sequence[str]]) -> list[str]:
    out: list[str] = []
    for item in items:
        if isinstance(item, str):
            out.append(f" - {item}")
        else:
            out.extend(f"  - {sub}" for sub in item)
    return out


def compute_simple_env_info(ws: Any, model_id: str) -> str:
    cwd = str(getattr(ws, "root", ".")) if ws is not None else "."
    git = is_git_repo(ws) if ws is not None else False
    platform = _run(ws, "uname -s")[1].lower() if ws is not None else ""
    uname_sr = _run(ws, "uname -sr")[1] if ws is not None else ""
    items: list[str | Sequence[str]] = [
        f"Primary working directory: {cwd}",
        [f"Is a git repository: {'true' if git else 'false'}"],
        f"Platform: {platform or 'unknown'}",
        "Shell: bash",
        f"OS Version: {uname_sr or 'unknown'}",
        f"You are powered by the model {model_id}.",
    ]
    return "\n".join(["# Environment", "You have been invoked in the following environment: ", *prepend_bullets(items)])


def compute_env_info(ws: Any, model_id: str, additional_working_directories: Sequence[str] = ()) -> str:
    cwd = str(getattr(ws, "root", ".")) if ws is not None else "."
    git = is_git_repo(ws) if ws is not None else False
    platform = _run(ws, "uname -s")[1].lower() if ws is not None else ""
    uname_sr = _run(ws, "uname -sr")[1] if ws is not None else ""
    dirs = list(additional_working_directories)
    additional = f"Additional working directories: {', '.join(dirs)}\n" if dirs else ""
    return (
        "Here is useful information about the environment you are running in:\n"
        "<env>\n"
        f"Working directory: {cwd}\n"
        f"Is directory a git repo: {'Yes' if git else 'No'}\n"
        f"{additional}Platform: {platform or 'unknown'}\n"
        "Shell: bash\n"
        f"OS Version: {uname_sr or 'unknown'}\n"
        "</env>\n"
        f"You are powered by the model {model_id}."
    )


AGENT_NOTES = """Notes:
- Agent threads always have their cwd reset between bash calls, as a result please only use absolute file paths.
- In your final response, share file paths (always absolute, never relative) that are relevant to the task. \
Include code snippets only when the exact text is load-bearing (e.g., a bug you found, a function signature the \
caller asked for) — do not recap code you merely read.
- For clear communication with the user the assistant MUST avoid using emojis.
- Do not use a colon before tool calls. Text like "Let me read the file:" followed by a read tool call should just \
be "Let me read the file." with a period."""


def enhance_system_prompt_with_env_details(
    prompt_sections: Sequence[str],
    model: str,
    additional_working_directories: Sequence[str] = (),
    workspace: Any = None,
) -> tuple[str, ...]:
    return (*prompt_sections, AGENT_NOTES, compute_env_info(workspace, model, additional_working_directories))


def tdd_contract_section() -> str:
    return _file_section("tdd-contract.md")()


def _file_section(filename: str) -> Callable[[], str]:
    return lambda: render_prompt(read_system_prompt_file(filename), TDD_PROMPT_VARS, strip_comments=False)


def get_mcp_instructions_section(mcp_clients: Sequence[Any]) -> str | None:
    from app.services.mcp.client import get_mcp_instructions
    from app.utils.attachments import is_mcp_instructions_delta_enabled

    return None if is_mcp_instructions_delta_enabled() else get_mcp_instructions(mcp_clients)


EXPLORE_AGENT_MIN_QUERIES = 3
VERIFICATION_AGENT_TYPE = "verification"
EXPLORE_AGENT_TYPE = "Explore"


def get_session_specific_guidance_section(enabled_tools: frozenset[str], has_skills: bool) -> str | None:
    has_agent = "Agent" in enabled_tools
    search_tools = "the Glob or Grep"
    items: list[str] = []
    if "AskUserQuestion" in enabled_tools:
        items.append("If you do not understand why the user has denied a tool call, use the AskUserQuestion to ask "
                     "them.")
    if has_agent:
        items.append(
            "Use the Agent tool with specialized agents when the task at hand matches the agent's description. "
            "Subagents are valuable for parallelizing independent queries or for protecting the main context window "
            "from excessive results, but they should not be used excessively when not needed. Importantly, avoid "
            "duplicating work that subagents are already doing - if you delegate research to a subagent, do not also "
            "perform the same searches yourself.")
        items.append(f"For simple, directed codebase searches (e.g. for a specific file/class/function) use "
                     f"{search_tools} directly.")
        items.append(
            f"For broader codebase exploration and deep research, use the Agent tool with "
            f"subagent_type={EXPLORE_AGENT_TYPE}. This is slower than using {search_tools} directly, so use this only "
            "when a simple, directed search proves to be insufficient or when your task will clearly require more "
            f"than {EXPLORE_AGENT_MIN_QUERIES} queries.")
    if has_skills and "Skill" in enabled_tools:
        items.append(
            "/<skill-name> (e.g., /commit) is shorthand for users to invoke a user-invocable skill. When executed, "
            "the skill gets expanded to a full prompt. Use the Skill tool to execute them. IMPORTANT: Only use Skill "
            "for skills listed in its user-invocable skills section - do not guess or use built-in CLI commands.")
    from app.tools.agent_tool.load_agents_dir import is_verification_agent_enabled

    if has_agent and is_verification_agent_enabled():
        items.append(
            "The contract: when non-trivial implementation happens on your turn, independent adversarial verification "
            "must happen before you report completion \u2014 regardless of who did the implementing (you directly, a "
            "fork you spawned, or a subagent). You are the one reporting to the user; you own the gate. Non-trivial "
            "means: 3+ file edits, backend/API changes, or infrastructure changes. Spawn the Agent tool with "
            f'subagent_type="{VERIFICATION_AGENT_TYPE}". Your own checks, caveats, and a fork\'s self-checks do NOT '
            "substitute \u2014 only the verifier assigns a verdict; you cannot self-assign PARTIAL. Pass the original "
            "user request, all files changed (by anyone), the approach, and the plan file path if applicable. Flag "
            "concerns if you have them but do NOT share test results or claim things work. On FAIL: fix, resume the "
            "verifier with its findings plus your fix, repeat until PASS. On PASS: spot-check it \u2014 re-run 2-3 "
            "commands from its report, confirm every PASS has a Command run block with output that matches your "
            "re-run. If any PASS lacks a command block or diverges, resume the verifier with the specifics. On "
            "PARTIAL (from the verifier): report what passed and what could not be verified.")
    if not items:
        return None
    return "\n".join(["# Session-specific guidance", *(f" - {item}" for item in items)])


def get_memory_section(ws: Any) -> str | None:
    from app.bootstrap.state import get_original_cwd
    from app.memdir.memdir import load_memory_prompt
    from app.utils.session_storage_portable import get_project_dir
    from app.utils.settings.settings import SettingsLocations, load_settings

    root = get_original_cwd(ws)
    locations = SettingsLocations(project_root=Path(root))
    return load_memory_prompt(root, str(get_project_dir(root)), locations, settings=load_settings(locations))


def get_system_prompt(
    ws: Any,
    model_id: str,
    mcp_clients: Sequence[Any] = (),
    enabled_tools: frozenset[str] = frozenset(),
    has_skills: bool = False,
) -> list[SystemPromptSection]:
    static = [systemPromptSection(name, _file_section(filename)) for name, filename in STATIC_SECTION_FILES]
    dynamic = [
        systemPromptSection("session_guidance",
                            lambda: get_session_specific_guidance_section(enabled_tools, has_skills)),
        systemPromptSection("memory", lambda: get_memory_section(ws)),
        systemPromptSection("env_info_simple", lambda: compute_simple_env_info(ws, model_id)),
        DANGEROUS_uncachedSystemPromptSection(
            "mcp_instructions",
            lambda: get_mcp_instructions_section(mcp_clients),
            "MCP servers connect/disconnect between turns",
        ),
    ]
    return [*static, SYSTEM_PROMPT_DYNAMIC_BOUNDARY, *dynamic]


def get_default_branch(ws: Any) -> str:
    code, out = _run(ws, "git symbolic-ref --quiet --short refs/remotes/origin/HEAD")
    if code == 0 and out.startswith("origin/"):
        return out[len("origin/"):]
    for candidate in ("main", "master"):
        if _run(ws, f"git show-ref --verify --quiet refs/remotes/origin/{candidate}")[0] == 0:
            return candidate
    return "main"


def get_branch(ws: Any) -> str:
    code, out = _run(ws, "git symbolic-ref --quiet --short HEAD")
    return out if code == 0 and out else "HEAD"


def get_git_status(ws: Any) -> str | None:
    if ws is None or not is_git_repo(ws):
        return None
    branch = get_branch(ws)
    main_branch = get_default_branch(ws)
    status = _run(ws, "git --no-optional-locks status --short")[1]
    log = _run(ws, "git --no-optional-locks log --oneline -n 5")[1]
    user_name = _run(ws, "git config user.name")[1]
    if len(status) > MAX_STATUS_CHARS:
        status = (status[:MAX_STATUS_CHARS] + "\n... (truncated because it exceeds 2k characters. "
                  'If you need more information, run "git status" using BashTool)')
    parts = [
        (
            "This is the git status at the start of the conversation. Note that this status is a snapshot "
            "in time, and will not update during the conversation."
        ),
        f"Current branch: {branch}",
        f"Main branch (you will usually use this for PRs): {main_branch}",
        *([f"Git user: {user_name}"] if user_name else []),
        f"Status:\n{status or '(clean)'}",
        f"Recent commits:\n{log}",
    ]
    return "\n\n".join(parts)


def get_system_context(ws: Any) -> dict[str, str]:
    git_status = get_git_status(ws)
    return {"gitStatus": git_status} if git_status else {}


def get_user_context(
    ws: Any,
    *,
    today: Callable[[], datetime.date] = datetime.date.today,
    env: Mapping[str, str] | None = None,
    home: str | None = None,
) -> dict[str, str]:
    environ = env if env is not None else os.environ
    claude_md = ""
    if not is_env_truthy(environ.get("TDDAGENTS_DISABLE_MEMORY_FILES")):
        claude_md = get_claude_mds(get_memory_files(ws, env=environ, home=home))
    context: dict[str, str] = {}
    if claude_md:
        context["claudeMd"] = claude_md
    context["currentDate"] = f"Today's date is {today().isoformat()}."
    return context


def append_system_context(system_prompt: Sequence[str], context: Mapping[str, str]) -> list[str]:
    tail = "\n".join(f"{key}: {value}" for key, value in context.items())
    return [s for s in (*system_prompt, tail) if s]


def prepend_user_context(messages: Sequence[Message], context: Mapping[str, str]) -> list[Message]:
    if not context:
        return list(messages)
    body = "\n".join(f"# {key}\n{value}" for key, value in context.items())
    content = (
        f"<system-reminder>\n{USER_CONTEXT_PREAMBLE}\n{body}\n\n      {USER_CONTEXT_FOOTER}\n"
        "</system-reminder>\n"
    )
    return [HumanMessage(content=content, additional_kwargs={"is_meta": True}), *messages]


@dataclass
class SessionContext:
    user_context: dict[str, str]
    system_context: dict[str, str]
    section_cache: PromptSectionCache = field(default_factory=PromptSectionCache)


_SESSIONS: dict[str, SessionContext] = {}


def get_session_context(run_id: str, ws: Any) -> SessionContext:
    session = _SESSIONS.get(run_id)
    if session is None:
        session = SessionContext(user_context=get_user_context(ws), system_context=get_system_context(ws))
        _SESSIONS[run_id] = session
    return session


def reset_session_context(run_id: str | None = None) -> None:
    if run_id is None:
        _SESSIONS.clear()
    else:
        _SESSIONS.pop(run_id, None)


__all__ = [
    "AGENT_NOTES",
    "SessionContext",
    "append_system_context",
    "compute_env_info",
    "compute_simple_env_info",
    "enhance_system_prompt_with_env_details",
    "get_git_status",
    "get_session_context",
    "get_session_specific_guidance_section",
    "get_system_context",
    "get_system_prompt",
    "get_user_context",
    "prepend_user_context",
    "reset_session_context",
]

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import (
    Any,
    Literal,
    Protocol,
    cast,
    runtime_checkable,
)

from langchain_core.messages import ToolMessage

from app.constants.tool_limits import MAX_TOOL_RESULT_BYTES
from app.state.app_state_store import AppState, AppStateStore
from app.types.permissions import (
    PermissionMode,
    PermissionResult,
    ToolPermissionContext,
)
from app.utils.file_history import UpdateFileHistoryState, noop_update_file_history_state
from app.utils.file_state_cache import FileState
from app.utils.messages import Message
from app.utils.permissions.denial_tracking import DenialTrackingState


def default_map_result(result: ToolResult, tool_use_id: str) -> ToolMessage:
    status = "error" if result.is_error else "success"
    additional_kwargs: dict[str, Any] = {}
    if result.hook_stopped_continuation:
        additional_kwargs["hook_stopped_continuation"] = True
    if result.system_reminder:
        additional_kwargs["system_reminder"] = result.system_reminder
    if result.is_error:
        additional_kwargs["is_error"] = True
    if result.exit_code is not None:
        additional_kwargs["exit_code"] = result.exit_code
    if result.metadata is not None:
        additional_kwargs["tool_use_result"] = result.metadata

    return ToolMessage(
        content=list(result.content_blocks) if result.content_blocks else result.content,
        tool_call_id=tool_use_id,
        status=status,
        additional_kwargs=additional_kwargs,
    )


InterruptBehavior = Literal["cancel", "block"]


@dataclass(frozen=True, slots=True)
class SearchOrRead:
    is_search: bool
    is_read: bool
    is_list: bool = False


@runtime_checkable
class Tool(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def prompt(self) -> str: ...

    @property
    def input_schema(self) -> dict[str, Any]: ...

    @property
    def aliases(self) -> tuple[str, ...]: ...

    @property
    def is_mcp(self) -> bool: ...

    def description(self, input: dict[str, Any]) -> str: ...
    def user_facing_name(self, input: dict[str, Any] | None) -> str: ...
    def render_tool_use_message(self, input: dict[str, Any], verbose: bool, context: Any = None) -> str | None: ...
    def backfill_observable_input(self, input: dict[str, Any], context: ToolContext) -> None: ...
    def get_tool_use_summary(self, input: dict[str, Any] | None, context: Any = None) -> str | None: ...
    def get_activity_description(self, input: dict[str, Any] | None, context: Any = None) -> str | None: ...
    def is_search_or_read_command(self, input: dict[str, Any]) -> SearchOrRead | None: ...
    def interrupt_behavior(self) -> InterruptBehavior: ...
    def render_tool_result_message(self, output: Any, verbose: bool, context: Any = None) -> str | None: ...
    def is_enabled(self) -> bool: ...
    def is_concurrency_safe(self, input: dict[str, Any]) -> bool: ...
    def is_read_only(self, input: dict[str, Any]) -> bool: ...
    def is_destructive(self, input: dict[str, Any]) -> bool: ...
    def is_implementation_writer(self) -> bool: ...
    def is_test_writer(self) -> bool: ...
    def validate_input(self, input: dict[str, Any], context: ToolContext) -> ValidationResult: ...

    def check_permissions(
        self, input: dict[str, Any], context: ToolContext
    ) -> Awaitable[PermissionResult] | PermissionResult: ...
    def call(self, input: dict[str, Any], context: ToolContext) -> Awaitable[ToolResult]: ...
    def map_result(self, result: ToolResult, tool_use_id: str) -> ToolMessage: ...


RenderToolUseMessage = (
    Callable[[dict[str, Any], bool], str | None] | Callable[[dict[str, Any], bool, Any], str | None]
)
RenderToolResultMessage = Callable[[Any, bool], str | None] | Callable[[Any, bool, Any], str | None]


def takes_context(fn: Callable[..., Any]) -> bool:
    try:
        parameters = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    positional = 0
    for parameter in parameters:
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            return True
        if parameter.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
            positional += 1
    return positional >= 3


def render_input_as_key_values(input: dict[str, Any]) -> str:
    return ", ".join(f"{key}: {json.dumps(value, ensure_ascii=False, separators=(',', ':'))}"
                     for key, value in input.items())


@dataclass(frozen=True, slots=True)
class BuiltTool:
    name: str
    prompt: str
    _call: Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult] | ToolResult]
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    aliases: tuple[str, ...] = ()
    is_mcp: bool = False
    max_result_size_chars: float = MAX_TOOL_RESULT_BYTES
    _description: Callable[[dict[str, Any]], str] = field(default_factory=lambda: (lambda args: ""))
    _is_enabled: Callable[[], bool] = field(default_factory=lambda: (lambda: True))
    _is_concurrency_safe: Callable[[dict[str, Any]], bool] = field(default_factory=lambda: (lambda args: False))
    _is_read_only: Callable[[dict[str, Any]], bool] = field(default_factory=lambda: (lambda args: False))
    _is_destructive: Callable[[dict[str, Any]], bool] = field(default_factory=lambda: (lambda args: False))
    _is_implementation_writer: Callable[[], bool] = field(default_factory=lambda: (lambda: False))
    _is_test_writer: Callable[[], bool] = field(default_factory=lambda: (lambda: False))
    _requires_user_interaction: Callable[[dict[str, Any]], bool] | Callable[[], bool] = field(
        default_factory=lambda: (lambda args: False)
    )
    _validate_input: Callable[[dict[str, Any], ToolContext], ValidationResult] = field(
        default_factory=lambda: (lambda args, ctx: ValidationResult(valid=True))
    )
    _check_permissions: Callable[[dict[str, Any], ToolContext], Awaitable[PermissionResult] | PermissionResult] = (
        field(default_factory=lambda: (lambda args, ctx: PermissionResult(behavior="allow")))
    )
    _map_result: Callable[[ToolResult, str], ToolMessage] = default_map_result
    _prepare_permission_matcher: Callable[[dict[str, Any]], Callable[[str], bool]] | None = None
    _user_facing_name: Callable[[dict[str, Any] | None], str] | None = None
    _render_tool_use_message: RenderToolUseMessage | None = None
    _backfill_observable_input: Callable[[dict[str, Any], ToolContext], None] | None = None
    _get_tool_use_summary: Callable[[dict[str, Any] | None, Any], str | None] | None = None
    _get_activity_description: Callable[[dict[str, Any] | None, Any], str | None] | None = None
    _is_search_or_read_command: Callable[[dict[str, Any]], SearchOrRead] | None = None
    _interrupt_behavior: Callable[[], InterruptBehavior] | None = None
    _render_tool_result_message: RenderToolResultMessage | None = None

    def description(self, input: dict[str, Any]) -> str:
        return self._description(input)

    def user_facing_name(self, input: dict[str, Any] | None) -> str:
        return self._user_facing_name(input) if self._user_facing_name is not None else self.name

    def render_tool_use_message(self, input: dict[str, Any], verbose: bool, context: Any = None) -> str | None:
        fn = self._render_tool_use_message
        if fn is None:
            return render_input_as_key_values(input)
        if takes_context(fn):
            return cast(Callable[[dict[str, Any], bool, Any], str | None], fn)(input, verbose, context)
        return cast(Callable[[dict[str, Any], bool], str | None], fn)(input, verbose)

    def backfill_observable_input(self, input: dict[str, Any], context: ToolContext) -> None:
        if self._backfill_observable_input is not None:
            self._backfill_observable_input(input, context)

    def get_tool_use_summary(self, input: dict[str, Any] | None, context: Any = None) -> str | None:
        if self._get_tool_use_summary is None:
            return None
        return self._get_tool_use_summary(input, context)

    def get_activity_description(self, input: dict[str, Any] | None, context: Any = None) -> str | None:
        if self._get_activity_description is None:
            return None
        return self._get_activity_description(input, context)

    def is_search_or_read_command(self, input: dict[str, Any]) -> SearchOrRead | None:
        return self._is_search_or_read_command(input) if self._is_search_or_read_command is not None else None

    def interrupt_behavior(self) -> InterruptBehavior:
        return self._interrupt_behavior() if self._interrupt_behavior is not None else "block"

    def render_tool_result_message(self, output: Any, verbose: bool, context: Any = None) -> str | None:
        fn = self._render_tool_result_message
        if fn is None:
            return None
        if takes_context(fn):
            return cast(Callable[[Any, bool, Any], str | None], fn)(output, verbose, context)
        return cast(Callable[[Any, bool], str | None], fn)(output, verbose)

    def is_enabled(self) -> bool:
        try:
            return bool(self._is_enabled())
        except Exception:
            return False

    def is_concurrency_safe(self, input: dict[str, Any]) -> bool:
        try:
            return bool(self._is_concurrency_safe(input))
        except Exception:
            return False

    def is_read_only(self, input: dict[str, Any]) -> bool:
        try:
            return bool(self._is_read_only(input))
        except Exception:
            return False

    def is_destructive(self, input: dict[str, Any]) -> bool:
        try:
            return bool(self._is_destructive(input))
        except Exception:
            return False

    def is_implementation_writer(self) -> bool:
        try:
            return bool(self._is_implementation_writer())
        except Exception:
            return False

    def is_test_writer(self) -> bool:
        try:
            return bool(self._is_test_writer())
        except Exception:
            return False

    def requires_user_interaction(self, input: dict[str, Any] | None = None) -> bool:
        fn: Callable[..., Any] = self._requires_user_interaction
        try:
            if input is not None:
                try:
                    return bool(fn(input))
                except TypeError:
                    return bool(fn())
            return bool(fn())
        except Exception:
            return False

    def validate_input(self, input: dict[str, Any], context: ToolContext) -> ValidationResult:
        try:
            return self._validate_input(input, context)
        except Exception as exc:
            return ValidationResult(valid=False, message=str(exc))

    async def check_permissions(self, input: dict[str, Any], context: ToolContext) -> PermissionResult:
        res = self._check_permissions(input, context)
        if inspect.isawaitable(res):
            return await res
        return res

    async def call(self, input: dict[str, Any], context: ToolContext) -> ToolResult:
        res = self._call(input, context)
        if inspect.isawaitable(res):
            return await res
        return res

    def map_result(self, result: ToolResult, tool_use_id: str) -> ToolMessage:
        return self._map_result(result, tool_use_id)

    def prepare_permission_matcher(self, input: dict[str, Any]) -> Callable[[str], bool] | None:
        if self._prepare_permission_matcher is None:
            return None
        return self._prepare_permission_matcher(input)


def build_tool(
    *,
    name: str,
    prompt: str,
    call: Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult] | ToolResult],
    input_schema: dict[str, Any] | None = None,
    description: Callable[[dict[str, Any]], str] | None = None,
    is_enabled: Callable[[], bool] | None = None,
    is_concurrency_safe: Callable[[dict[str, Any]], bool] | None = None,
    is_read_only: Callable[[dict[str, Any]], bool] | None = None,
    is_destructive: Callable[[dict[str, Any]], bool] | None = None,
    is_implementation_writer: Callable[[], bool] | bool = False,
    is_test_writer: Callable[[], bool] | bool = False,
    requires_user_interaction: (
        Callable[[dict[str, Any]], bool] | Callable[[], bool] | None
    ) = None,
    validate_input: Callable[[dict[str, Any], ToolContext], ValidationResult] | None = None,
    check_permissions: Callable[[dict[str, Any], ToolContext], Awaitable[PermissionResult] | PermissionResult]
    | None = None,
    map_result: Callable[[ToolResult, str], ToolMessage] | None = None,
    aliases: Sequence[str] = (),
    is_mcp: bool = False,
    max_result_size_chars: float = MAX_TOOL_RESULT_BYTES,
    prepare_permission_matcher: Callable[[dict[str, Any]], Callable[[str], bool]] | None = None,
    user_facing_name: Callable[[dict[str, Any] | None], str] | None = None,
    render_tool_use_message: RenderToolUseMessage | None = None,
    backfill_observable_input: Callable[[dict[str, Any], ToolContext], None] | None = None,
    get_tool_use_summary: Callable[[dict[str, Any] | None, Any], str | None] | None = None,
    get_activity_description: Callable[[dict[str, Any] | None, Any], str | None] | None = None,
    is_search_or_read_command: Callable[[dict[str, Any]], SearchOrRead] | None = None,
    interrupt_behavior: Callable[[], InterruptBehavior] | None = None,
    render_tool_result_message: RenderToolResultMessage | None = None,
) -> BuiltTool:
    if isinstance(is_implementation_writer, bool):
        impl_fn: Callable[[], bool] = (lambda: is_implementation_writer)
    else:
        impl_fn = is_implementation_writer

    if isinstance(is_test_writer, bool):
        test_fn: Callable[[], bool] = (lambda: is_test_writer)
    else:
        test_fn = is_test_writer

    return BuiltTool(
        name=name,
        prompt=prompt,
        _call=call,
        input_schema=input_schema if input_schema is not None else {"type": "object"},
        aliases=tuple(aliases),
        is_mcp=is_mcp,
        max_result_size_chars=max_result_size_chars,
        _description=description if description is not None else (lambda args: name),
        _is_enabled=is_enabled if is_enabled is not None else (lambda: True),
        _is_concurrency_safe=is_concurrency_safe if is_concurrency_safe is not None else (lambda args: False),
        _is_read_only=is_read_only if is_read_only is not None else (lambda args: False),
        _is_destructive=is_destructive if is_destructive is not None else (lambda args: False),
        _is_implementation_writer=impl_fn,
        _is_test_writer=test_fn,

        _requires_user_interaction=(
            requires_user_interaction if requires_user_interaction is not None else (lambda args: False)
        ),
        _validate_input=(
            validate_input if validate_input is not None else (lambda args, ctx: ValidationResult(valid=True))
        ),
        _check_permissions=(
            check_permissions
            if check_permissions is not None
            else (lambda args, ctx: PermissionResult(behavior="allow"))
        ),
        _map_result=map_result if map_result is not None else default_map_result,
        _prepare_permission_matcher=prepare_permission_matcher,
        _user_facing_name=user_facing_name,
        _render_tool_use_message=render_tool_use_message,
        _backfill_observable_input=backfill_observable_input,
        _get_tool_use_summary=get_tool_use_summary,
        _get_activity_description=get_activity_description,
        _is_search_or_read_command=is_search_or_read_command,
        _interrupt_behavior=interrupt_behavior,
        _render_tool_result_message=render_tool_result_message,
    )


def get_empty_tool_permission_context() -> ToolPermissionContext:
    return ToolPermissionContext(
        mode=PermissionMode.DEFAULT,
        additional_working_directories=(),
        always_allow_rules=(),
        always_deny_rules=(),
        always_ask_rules=(),
        is_bypass_permissions_mode_available=False,
    )


def tool_matches_name(tool: Tool, name: str) -> bool:
    return tool.name == name or name in getattr(tool, "aliases", ())


def find_tool_by_name(tools: Sequence[Tool], name: str) -> Tool | None:
    for tool in tools:
        if tool.name == name:
            return tool
    for tool in tools:
        if name in getattr(tool, "aliases", ()):
            return tool
    return None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    valid: bool
    message: str = ""
    error_code: int = 0


@dataclass(frozen=True, slots=True)
class ToolResult:
    content: str
    is_error: bool = False
    tool_use_id: str = ""
    system_reminder: str | None = None
    hook_stopped_continuation: bool = False
    context_modifier: Callable[[ToolContext], ToolContext] | None = None
    exit_code: int | None = None
    metadata: dict[str, Any] | None = None
    new_messages: tuple[Any, ...] = ()
    content_blocks: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class ContextModifier:
    tool_use_id: str
    modify_context: Callable[[ToolContext], ToolContext]


@dataclass(slots=True)
class CancelToken:
    cancelled: bool = False
    reason: str | None = None
    _listeners: list[Callable[[], None]] = field(default_factory=list)

    def cancel(self, reason: str | None = None) -> None:
        if self.cancelled:
            return
        self.reason = reason
        self.cancelled = True
        listeners, self._listeners = self._listeners, []
        for listener in listeners:
            listener()

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        if not self.cancelled:
            self._listeners.append(listener)

        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove


@dataclass(slots=True)
class ToolContext:
    cancel: CancelToken
    get_app_state: Callable[[], AppState]
    set_app_state: Callable[[Callable[[AppState], AppState]], None]
    set_app_state_for_tasks: Callable[[Callable[[AppState], AppState]], None] | None = None
    messages: tuple[Message, ...] = ()
    in_flight_tool_ids: set[str] = field(default_factory=set)
    tools: tuple[Any, ...] = ()
    permission_context: Any = None
    workspace: Any = None
    hook_dispatcher: Any = None
    read_file_state: dict[str, FileState] = field(default_factory=dict)
    refresh_tools: Callable[[], tuple[Any, ...]] | None = None
    run_id: str = ""
    agent_id: str | None = None
    agent_type: str | None = None
    local_denial_tracking: DenialTrackingBox | None = None
    auto_mode_classifier: Callable[..., Any] | None = None
    content_replacement_state: ContentReplacementState | None = None
    agent_memory_store: Any = None
    cost_tracker: Any = None
    transcript_path: str | None = None
    transcript_store: Any = None
    command_queue: Any = None
    skill_registry: Any = None
    mcp_clients: tuple[Any, ...] = ()
    main_loop_model: str | None = None
    tool_use_id: str | None = None
    agent_system_prompt: tuple[str, ...] | None = None
    custom_system_prompt: str | None = None
    append_system_prompt: str | None = None
    thinking_config: Any = None
    omit_claude_md: bool = False
    omit_git_status: bool = False
    critical_system_reminder: str | None = None
    shares_app_state: bool = True
    extra_user_context: Mapping[str, str] | None = None
    nested_memory_attachment_triggers: set[str] = field(default_factory=set)
    loaded_nested_memory_paths: set[str] = field(default_factory=set)
    tdd_plan_path: str | None = None
    session_plans: Any = None
    can_use_tool: Callable[..., Any] | None = None
    record_permission_denial: Callable[[str, str, Any], None] | None = None
    set_has_interruptible_tool_in_progress: Callable[[bool], None] | None = None
    on_progress: Callable[[str, Mapping[str, Any]], None] | None = None
    request_prompt: Callable[[str, str | None], Callable[[Any], Awaitable[Any]]] | None = None
    on_stream_chunk: Callable[[Any], None] | None = None
    update_file_history_state: UpdateFileHistoryState = noop_update_file_history_state
    parent_message: Message | None = None
    sandbox_manager: Any = None


@dataclass
class ContentReplacementState:
    seen_ids: set[str] = field(default_factory=set)
    replacements: dict[str, str] = field(default_factory=dict)


@dataclass
class DenialTrackingBox:
    state: DenialTrackingState = field(default_factory=lambda: DenialTrackingState())


def root_set_app_state(context: Any) -> Callable[[Callable[[AppState], AppState]], None]:
    root: Callable[[Callable[[AppState], AppState]], None] | None = getattr(context, "set_app_state_for_tasks", None)
    if root is not None:
        return root
    setter: Callable[[Callable[[AppState], AppState]], None] = context.set_app_state
    return setter


def tool_context_for(
    store: AppStateStore,
    *,
    messages: tuple[Message, ...] = (),
    tools: tuple[Any, ...] = (),
    permission_context: Any = None,
    workspace: Any = None,
    hook_dispatcher: Any = None,
    refresh_tools: Callable[[], tuple[Any, ...]] | None = None,
    run_id: str = "",
    agent_id: str | None = None,
    agent_type: str | None = None,
    agent_memory_store: Any = None,
    cost_tracker: Any = None,
    transcript_path: str | None = None,
    transcript_store: Any = None,
    command_queue: Any = None,
    skill_registry: Any = None,
    mcp_clients: tuple[Any, ...] = (),
    main_loop_model: str | None = None,
    agent_system_prompt: tuple[str, ...] | None = None,
    omit_claude_md: bool = False,
    omit_git_status: bool = False,
    extra_user_context: Mapping[str, str] | None = None,
) -> ToolContext:
    return ToolContext(
        cancel=CancelToken(),
        get_app_state=store.get,
        set_app_state=store.update,
        messages=messages,
        tools=tools,
        permission_context=permission_context,
        workspace=workspace,
        hook_dispatcher=hook_dispatcher,
        refresh_tools=refresh_tools,
        run_id=run_id,
        agent_id=agent_id,
        agent_type=agent_type,
        agent_memory_store=agent_memory_store,
        cost_tracker=cost_tracker,
        transcript_path=transcript_path,
        transcript_store=transcript_store,
        command_queue=command_queue,
        skill_registry=skill_registry,
        mcp_clients=mcp_clients,
        main_loop_model=main_loop_model,
        agent_system_prompt=agent_system_prompt,
        omit_claude_md=omit_claude_md,
        omit_git_status=omit_git_status,
        extra_user_context=extra_user_context,
    )


__all__ = [
    "ContextModifier",
    "PermissionResult",
    "Tool",
    "ToolResult",
    "ValidationResult",
    "build_tool",
    "default_map_result",
    "find_tool_by_name",
    "tool_matches_name",
]

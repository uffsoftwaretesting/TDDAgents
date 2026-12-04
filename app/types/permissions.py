from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.utils.settings.settings import SettingsLocations


@dataclass(frozen=True, slots=True)
class PermissionResult:
    behavior: str = "allow"
    updated_input: dict[str, Any] | None = None
    message: str = ""
    decision_reason: dict[str, Any] | None = None
    is_bash_security_check_for_misparsing: bool = False
    suggestions: tuple[Any, ...] | None = None
    blocked_path: str | None = None


class PermissionMode(StrEnum):
    DEFAULT = "default"
    ACCEPT_EDITS = "acceptEdits"
    PLAN = "plan"
    BYPASS_PERMISSIONS = "bypassPermissions"
    DONT_ASK = "dontAsk"
    AUTO = "auto"
    BUBBLE = "bubble"


EXTERNAL_PERMISSION_MODES: tuple[PermissionMode, ...] = (
    PermissionMode.DEFAULT,
    PermissionMode.ACCEPT_EDITS,
    PermissionMode.PLAN,
    PermissionMode.BYPASS_PERMISSIONS,
    PermissionMode.DONT_ASK,
)

INTERNAL_PERMISSION_MODES: tuple[PermissionMode, ...] = (
    *EXTERNAL_PERMISSION_MODES,
    PermissionMode.AUTO,
    PermissionMode.BUBBLE,
)

PERMISSION_MODES: tuple[PermissionMode, ...] = (*EXTERNAL_PERMISSION_MODES, PermissionMode.AUTO)


class PermissionBehavior(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"
    PASSTHROUGH = "passthrough"


class PermissionRuleSource(StrEnum):
    USER_SETTINGS = "userSettings"
    PROJECT_SETTINGS = "projectSettings"
    LOCAL_SETTINGS = "localSettings"
    FLAG_SETTINGS = "flagSettings"
    POLICY_SETTINGS = "policySettings"
    CLI_ARG = "cliArg"
    COMMAND = "command"
    SESSION = "session"


@dataclass(frozen=True, slots=True)
class PermissionRule:
    tool_name: str
    rule_behavior: PermissionBehavior = PermissionBehavior.ALLOW
    rule_content: str | None = None
    source: PermissionRuleSource = PermissionRuleSource.SESSION


@dataclass(frozen=True, slots=True)
class ToolPermissionContext:
    mode: PermissionMode = PermissionMode.DEFAULT
    pre_plan_mode: PermissionMode | None = None
    always_allow_rules: tuple[PermissionRule, ...] = ()
    always_deny_rules: tuple[PermissionRule, ...] = ()
    always_ask_rules: tuple[PermissionRule, ...] = ()
    is_bypass_permissions_mode_available: bool = False
    additional_working_directories: tuple[str, ...] = ()
    should_avoid_permission_prompts: bool = False
    settings_roots: Mapping[PermissionRuleSource, str] = field(default_factory=dict)
    stripped_dangerous_rules: tuple[PermissionRule, ...] = ()
    settings_locations: SettingsLocations | None = None


MODE_TITLES: Mapping[PermissionMode, str] = {
    PermissionMode.DEFAULT: "Default",
    PermissionMode.PLAN: "Plan Mode",
    PermissionMode.ACCEPT_EDITS: "Accept edits",
    PermissionMode.BYPASS_PERMISSIONS: "Bypass Permissions",
    PermissionMode.DONT_ASK: "Don't Ask",
    PermissionMode.AUTO: "Auto mode",
}


def permission_mode_title(mode: PermissionMode | str) -> str:
    try:
        return MODE_TITLES[PermissionMode(mode)]
    except (ValueError, KeyError):
        return MODE_TITLES[PermissionMode.DEFAULT]

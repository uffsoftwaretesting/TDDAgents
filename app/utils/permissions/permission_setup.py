from __future__ import annotations

import dataclasses

from app.state.app_state_store import AppState
from app.types.permissions import PermissionMode, ToolPermissionContext


def prepare_context_for_plan_mode(context: ToolPermissionContext) -> ToolPermissionContext:
    if context.mode == PermissionMode.PLAN:
        return context
    return dataclasses.replace(context, pre_plan_mode=context.mode)


def transition_permission_mode(
    from_mode: PermissionMode, to_mode: PermissionMode, context: ToolPermissionContext
) -> ToolPermissionContext:
    if from_mode == to_mode:
        return context
    if to_mode == PermissionMode.PLAN:
        return prepare_context_for_plan_mode(context)
    if from_mode == PermissionMode.PLAN and context.pre_plan_mode is not None:
        return dataclasses.replace(context, pre_plan_mode=None)
    return context


def handle_plan_mode_transition(state: AppState, from_mode: PermissionMode, to_mode: PermissionMode) -> AppState:
    if to_mode == PermissionMode.PLAN and from_mode != PermissionMode.PLAN:
        return dataclasses.replace(state, needs_plan_mode_exit_attachment=False)
    if from_mode == PermissionMode.PLAN and to_mode != PermissionMode.PLAN:
        return dataclasses.replace(state, needs_plan_mode_exit_attachment=True, has_exited_plan_mode=True)
    return state


def set_permission_mode(state: AppState, to_mode: PermissionMode) -> AppState:
    context = state.tool_permission_context
    from_mode = context.mode
    if from_mode == to_mode:
        return state
    state = handle_plan_mode_transition(state, from_mode, to_mode)
    context = transition_permission_mode(from_mode, to_mode, context)
    return dataclasses.replace(state, tool_permission_context=dataclasses.replace(context, mode=to_mode))


def create_disabled_bypass_permissions_context(context: ToolPermissionContext) -> ToolPermissionContext:
    if context.mode == PermissionMode.BYPASS_PERMISSIONS:
        context = dataclasses.replace(context, mode=PermissionMode.DEFAULT)
    return dataclasses.replace(context, is_bypass_permissions_mode_available=False)


__all__ = [
    "create_disabled_bypass_permissions_context",
    "handle_plan_mode_transition",
    "prepare_context_for_plan_mode",
    "set_permission_mode",
    "transition_permission_mode",
]

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from app.bootstrap.state import SessionBootstrap
from app.tdd.ledger import PhaseLedger, TestFloor, TestRunRecord
from app.tdd.plan import TddPlan
from app.tdd.project_config import ProjectConfig
from app.types.permissions import ToolPermissionContext
from app.utils.file_history import FileHistoryState
from app.utils.permissions.denial_tracking import DenialTrackingState
from app.utils.sdk_event_queue import SdkEventQueue

if TYPE_CHECKING:
    from app.types.plugin import LoadedPlugin, PluginError

InstallationState = Literal["pending", "installing", "installed", "failed"]


@dataclass(frozen=True, slots=True)
class MarketplaceInstallationStatus:
    name: str
    status: InstallationState
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PluginInstallationStatus:
    id: str
    name: str
    status: InstallationState
    error: str | None = None


@dataclass(frozen=True, slots=True)
class InstallationStatus:
    marketplaces: tuple[MarketplaceInstallationStatus, ...] = ()
    plugins: tuple[PluginInstallationStatus, ...] = ()


@dataclass(frozen=True, slots=True)
class PluginsState:
    enabled: tuple[LoadedPlugin, ...] = ()
    disabled: tuple[LoadedPlugin, ...] = ()
    commands: tuple[Any, ...] = ()
    errors: tuple[PluginError, ...] = ()
    installation_status: InstallationStatus = field(default_factory=InstallationStatus)
    needs_refresh: bool = False


@dataclass(frozen=True, slots=True)
class AppState:
    phase_ledger: PhaseLedger = field(default_factory=PhaseLedger)
    todos: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    tool_permission_context: ToolPermissionContext = field(default_factory=ToolPermissionContext)
    denial_tracking: DenialTrackingState | None = None
    last_test_run: TestRunRecord | None = None
    test_floor: TestFloor | None = None
    tasks: Mapping[str, Any] = field(default_factory=dict)
    tdd_plan: TddPlan = field(default_factory=TddPlan)
    tdd_paused: bool = False
    tdd_item_test_baseline: str | None = None
    tdd_item_test_hashes: Mapping[str, str] | None = None
    project_config: ProjectConfig | None = None
    project_config_issues: tuple[str, ...] = ()
    has_exited_plan_mode: bool = False
    needs_plan_mode_exit_attachment: bool = False
    file_history: FileHistoryState = field(default_factory=FileHistoryState)
    bootstrap: SessionBootstrap = field(default_factory=SessionBootstrap)
    sdk_events: SdkEventQueue = field(default_factory=SdkEventQueue, compare=False)
    plugins: PluginsState = field(default_factory=PluginsState)
    mcp_plugin_reconnect_key: int = 0


@dataclass(slots=True)
class AppStateStore:
    state: AppState = AppState()

    def get(self) -> AppState:
        return self.state

    listeners: list[Callable[[], None]] = field(default_factory=list)

    def update(self, updater: Callable[[AppState], AppState]) -> None:
        previous = self.state
        self.state = updater(previous)
        if self.state is not previous:
            for listener in tuple(self.listeners):
                listener()

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self.listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self.listeners:
                self.listeners.remove(listener)

        return unsubscribe


def discard_app_state_update(updater: Callable[[AppState], AppState]) -> None:
    ...

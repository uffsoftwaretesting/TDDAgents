from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.tdd.ledger import PhaseLedger, TddPhase
from app.tdd.project_config import ProjectConfig, parse_project_config_text
from app.tdd.suite_fingerprint import context_test_file_hashes, context_test_fingerprint
from app.utils.session_storage_portable import get_project_dir

logger = logging.getLogger("TDDOrchestrator.Plan")

PLAN_FILE_NAME = "tdd-plan.json"


class PlanError(ValueError):
    ...


class ItemStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"


@dataclass(frozen=True, slots=True)
class PlanItem:
    id: str
    text: str
    status: ItemStatus = ItemStatus.PENDING
    completed_by: PhaseLedger | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class TddPlan:
    items: tuple[PlanItem, ...] = ()

    @classmethod
    def from_texts(cls, texts: list[str] | tuple[str, ...]) -> TddPlan:
        plan = cls()
        for text in texts:
            plan = plan.add(text)
        return plan

    @property
    def current(self) -> PlanItem | None:
        return next((item for item in self.items if item.status != ItemStatus.DONE), None)

    @property
    def is_complete(self) -> bool:
        return self.current is None

    @property
    def done_count(self) -> int:
        return sum(1 for item in self.items if item.status == ItemStatus.DONE)

    def get(self, item_id: str) -> PlanItem:
        for item in self.items:
            if item.id == item_id:
                return item
        raise PlanError(f"No sub-requirement with id {item_id!r}.")

    def _next_id(self) -> str:
        numbers = [int(item.id) for item in self.items if item.id.isdigit()]
        return str(max(numbers, default=0) + 1)

    def _index(self, item_id: str) -> int:
        return self.items.index(self.get(item_id))

    def add(self, text: str, position: int | None = None) -> TddPlan:
        item = PlanItem(id=self._next_id(), text=_clean(text))
        items = list(self.items)
        items.insert(len(items) if position is None else _slot(position, len(items) + 1), item)
        return replace(self, items=tuple(items))

    def edit(self, item_id: str, text: str) -> TddPlan:
        index = self._index(item_id)
        items = list(self.items)
        items[index] = PlanItem(id=item_id, text=_clean(text), status=ItemStatus.PENDING)
        return replace(self, items=tuple(items))

    def remove(self, item_id: str) -> TddPlan:
        index = self._index(item_id)
        return replace(self, items=self.items[:index] + self.items[index + 1:])

    def move(self, item_id: str, position: int) -> TddPlan:
        index = self._index(item_id)
        items = list(self.items)
        item = items.pop(index)
        items.insert(_slot(position, len(items) + 1), item)
        return replace(self, items=tuple(items))

    def replace_pending(self, texts: list[str] | tuple[str, ...]) -> TddPlan:
        plan = replace(self, items=tuple(item for item in self.items if item.status == ItemStatus.DONE))
        for text in texts:
            plan = plan.add(text)
        return plan

    def complete_current(self, ledger: PhaseLedger) -> TddPlan:
        current = self.current
        if current is None:
            raise PlanError("Every sub-requirement is already done.")
        if not ledger.is_cycle_complete:
            raise PlanError(f"Sub-requirement {current.id} has no completed Red -> Green -> Refactor cycle.")
        index = self._index(current.id)
        items = list(self.items)
        items[index] = replace(current, status=ItemStatus.DONE, completed_by=ledger)
        return replace(self, items=tuple(items))

    def to_dict(self) -> dict[str, Any]:
        return {"items": [{"id": i.id, "text": i.text, "status": str(i.status)} for i in self.items]}

    @classmethod
    def from_dict(cls, data: Any) -> TddPlan:
        raw = data.get("items") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise PlanError("A plan file holds an object with an 'items' list.")
        items = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise PlanError("Each plan item is an object.")
            try:
                items.append(PlanItem(id=str(entry["id"]), text=_clean(str(entry["text"])),
                                      status=ItemStatus(entry.get("status", ItemStatus.PENDING))))
            except (KeyError, ValueError) as exc:
                raise PlanError(f"Invalid plan item {entry!r}: {exc}") from None
        return cls(items=tuple(items))


def _clean(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        raise PlanError("A sub-requirement needs text.")
    return stripped


def _slot(position: int, size: int) -> int:
    return min(max(position, 1), size) - 1


def render_plan(plan: TddPlan) -> str:
    if not plan.items:
        return "(no sub-requirements)"
    current = plan.current
    lines = []
    for item in plan.items:
        mark = "✔" if item.status == ItemStatus.DONE else "▶" if item is current else "·"
        lines.append(f"{mark} {item.id}. {item.text}")
    return "\n".join(lines)


IMPLEMENTATION_PLAN_HEADING = "Implementation Plan"

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_NUMBERED = re.compile(r"^(\s*)\d+[.)]\s+(.*\S)\s*$")


def parse_implementation_plan(plan_text: str) -> list[str]:
    lines = plan_text.splitlines()
    start, level = None, 0
    for index, line in enumerate(lines):
        heading = _HEADING.match(line)
        if heading and heading.group(2).strip().lower() == IMPLEMENTATION_PLAN_HEADING.lower():
            start, level = index + 1, len(heading.group(1))
            break
    if start is None:
        return []
    items: list[list[str]] = []
    indent: int | None = None
    item_open = False
    for line in lines[start:]:
        heading = _HEADING.match(line)
        if heading:
            if len(heading.group(1)) <= level:
                break
            item_open = False
            continue
        numbered = _NUMBERED.match(line)
        if numbered and (indent is None or len(numbered.group(1)) <= indent):
            indent = len(numbered.group(1))
            items.append([numbered.group(2)])
            item_open = True
        elif item_open and line.strip():
            items[-1].append(line.strip())
    return [" ".join(part for part in item if part) for item in items]


PROJECT_CONFIG_HEADING = "Project Configuration"

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")


def _section(lines: list[str], title: str) -> list[str] | None:
    start, level = None, 0
    fence: str | None = None
    for index, line in enumerate(lines):
        opened = _FENCE.match(line)
        if opened:
            fence = None if fence is not None and opened.group(1).startswith(fence) else fence or opened.group(1)
            continue
        heading = _HEADING.match(line) if fence is None else None
        if heading is None:
            continue
        if start is None and heading.group(2).strip().lower() == title.lower():
            start, level = index + 1, len(heading.group(1))
        elif start is not None and len(heading.group(1)) <= level:
            return lines[start:index]
    return None if start is None else lines[start:]


def _json_blocks(lines: list[str]) -> list[str]:
    blocks: list[str] = []
    fence: str | None = None
    body: list[str] = []
    is_json = False
    for line in lines:
        opened = _FENCE.match(line)
        if fence is None:
            if opened:
                fence, is_json, body = opened.group(1), opened.group(2).lower() == "json", []
            continue
        if opened and opened.group(1).startswith(fence) and not opened.group(2):
            if is_json:
                blocks.append("\n".join(body))
            fence = None
            continue
        body.append(line)
    return blocks


def parse_project_configuration(plan_text: str) -> tuple[ProjectConfig | None, tuple[str, ...]]:
    section = _section(plan_text.splitlines(), PROJECT_CONFIG_HEADING)
    if section is None:
        return None, (f'the plan has no "## {PROJECT_CONFIG_HEADING}" section',)
    blocks = _json_blocks(section)
    if len(blocks) != 1:
        found = "none" if not blocks else str(len(blocks))
        return None, ((f'the "{PROJECT_CONFIG_HEADING}" section must hold exactly one fenced json block (found '
                      f"{found})"),)
    return parse_project_config_text(blocks[0])


def plan_path(session_id: str, cwd: str | Path) -> Path:
    return get_project_dir(cwd) / session_id / PLAN_FILE_NAME


def save_plan(path: Path, plan: TddPlan) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_plan(path: Path) -> TddPlan | None:
    try:
        return TddPlan.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError, PlanError) as exc:
        logger.warning("Ignoring unreadable plan file %s: %s", path, exc)
        return None


def update_tdd_plan(context: Any, change: Callable[[TddPlan], TddPlan]) -> TddPlan:
    app_state = context.get_app_state()
    updated = change(app_state.tdd_plan)
    if updated.current != app_state.tdd_plan.current:
        ledger = app_state.phase_ledger
        reset_ledger = ledger.transition_to(TddPhase.RED)
        baseline = context_test_fingerprint(context)
        hashes = context_test_file_hashes(context)
        context.set_app_state(lambda s: replace(s, tdd_plan=updated, phase_ledger=reset_ledger, last_test_run=None,
                                                tdd_item_test_baseline=baseline, tdd_item_test_hashes=hashes))
    else:
        context.set_app_state(lambda state: replace(state, tdd_plan=updated))
    if context.tdd_plan_path:
        save_plan(Path(context.tdd_plan_path), updated)
    return updated

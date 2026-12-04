from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from app.state.app_state_store import AppState
from app.tdd.ledger import TddPhase


def tdd_state_after_file_rewind(state: AppState, baseline: str | None,
                                hashes: Mapping[str, str] | None) -> AppState:
    return replace(state, phase_ledger=state.phase_ledger.transition_to(TddPhase.RED), last_test_run=None,
                   tdd_item_test_baseline=baseline, tdd_item_test_hashes=hashes)


__all__ = ["tdd_state_after_file_rewind"]

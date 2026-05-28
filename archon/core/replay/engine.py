"""
Replay Engine — orchestrator around the pure state reducer.
Retrieves events from EventStore in canonical order and reconstructs state.

Roles:
    - Fetches events (ORDER BY step, event_id)
    - Feeds events through reduce_state()
    - Supports full_replay() and replay_until(step)
    - Does NOT trust stored state_after_hash (always recomputes)
"""

from copy import deepcopy
from typing import Dict, List, Optional, Tuple

from archon.core.events.store import EventStore
from archon.core.events.models import SystemicEvent
from archon.core.replay.state_reducer import reduce_state, _genesis_state, StateSnapshot
from archon.core.replay.exceptions import ReplayOrderViolation


class ReplayEngine:
    """
    Deterministic replay engine.
    Reconstructs state by replaying events from an EventStore.
    """

    def __init__(self, store: EventStore):
        self._store = store

    def full_replay(self) -> StateSnapshot:
        """
        Replay all events from genesis to the latest event.
        Returns the final reconstructed StateSnapshot.
        """
        events = self._store.get_events_range(0, 2**31 - 1)
        return self._replay_events(events)

    def replay_until(self, step: int) -> StateSnapshot:
        """
        Replay all events up to and including the given step.
        Returns the StateSnapshot at that step.
        """
        events = self._store.get_events_range(0, step)
        return self._replay_events(events)

    def _replay_events(self, events: List[SystemicEvent]) -> StateSnapshot:
        """Internal: replay a list of events from genesis, skipping the genesis marker event."""
        self._validate_ordering(events)

        state = _genesis_state()

        for event in events:
            # Skip the genesis event — it is a log marker, not a state transition.
            if event.action_type == "GENESIS":
                continue
            state = reduce_state(state, event)

        return state

    def _validate_ordering(self, events: List[SystemicEvent]) -> None:
        """Validate causal ordering: monotonicity + canonical sort order."""
        from archon.core.causality import CausalGraph
        graph = CausalGraph()
        for event in events:
            graph.add_event(event.event_id, event.causal_parent_ids, event.step)

        for i, event in enumerate(events):
            for pid in event.causal_parent_ids:
                if pid == "_ROOT_":
                    continue
                parent = self._store.get_event_by_id(pid)
                if parent is not None and event.step < parent.step:
                    raise ReplayOrderViolation(
                        f"Event at index {i} ({event.event_id}) has step {event.step} "
                        f"< parent '{pid}' step {parent.step} — violates causal monotonicity"
                    )

        for i in range(1, len(events)):
            prev = events[i - 1]
            curr = events[i]
            if curr.step < prev.step:
                raise ReplayOrderViolation(
                    f"Event at index {i} has step {curr.step} < previous step {prev.step}"
                )
            if curr.step == prev.step and curr.event_id < prev.event_id:
                raise ReplayOrderViolation(
                    f"Event at index {i} has same step but event_id {curr.event_id} "
                    f"< previous event_id {prev.event_id}"
                )

    # ── Ghost State ──────────────────────────────────────────────

    def snapshot_at(self, step: int) -> Tuple[StateSnapshot, List[SystemicEvent]]:
        """
        Fork the event log at a given step.

        Returns (state_at_step, remaining_events_after_step).
        The state is a deep copy — safe to mutate.
        Remaining events can be replaced and replayed via fork_replay().
        """
        events_before = self._store.get_events_range(0, step)
        state = self._replay_events(events_before)
        remaining = self._store.get_events_range(step + 1, 2**31 - 1)
        return (deepcopy(state), remaining)

    def fork_replay(
        self,
        from_state: StateSnapshot,
        alternative_events: List[SystemicEvent],
    ) -> StateSnapshot:
        """
        Replay alternative events from a forked state.
        Pure function — no database writes.
        Hash verification is disabled because alternative events have
        stale state_after_hash values (the forked state differs).
        """
        state = deepcopy(from_state)
        for ev in alternative_events:
            if ev.action_type == "GENESIS":
                continue
            state = reduce_state(state, ev, verify_hash=False)
        return state

    # ── Economic Accounting ──────────────────────────────────────

    def economic_trajectory(
        self,
        from_step: int = 0,
        to_step: Optional[int] = None,
    ) -> Dict[str, float]:
        """
        Aggregate cost fields across a range of steps.
        Returns total cost per category (compute, latency_ms, exposure, ...).
        """
        end = to_step if to_step is not None else 2**31 - 1
        events = self._store.get_events_range(from_step, end)
        totals: Dict[str, float] = {}
        for ev in events:
            for k, v in ev.cost.items():
                totals[k] = totals.get(k, 0.0) + v
        return totals

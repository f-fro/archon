"""
Replay Verifier — proves that a replay produced the correct state.
Checks EVERY step: reconstructed hash == stored state_after_hash.

Roles:
    - verify_integrity(): checks every event's hash
    - verify_final_state(): checks only the final state hash
    - verify_experiment(): checks against experiment manifest (I10)
    - Returns detailed verification report
"""

from typing import List, Optional, Tuple

from archon.determinism import stable_hash
from archon.core.events.models import SystemicEvent
from archon.core.replay.state_reducer import reduce_state, _genesis_state, StateSnapshot
from archon.core.replay.exceptions import ReplayHashMismatch


class VerificationReport:
    """Result of a replay verification."""

    def __init__(self):
        self.passed: bool = True
        self.total_events: int = 0
        self.verified_events: int = 0
        self.failures: List[ReplayHashMismatch] = []

    def __repr__(self) -> str:
        status = "PASSED" if self.passed else "FAILED"
        return (
            f"VerificationReport({status}, "
            f"{self.verified_events}/{self.total_events} verified, "
            f"{len(self.failures)} failures)"
        )


def verify_integrity(events: List[SystemicEvent]) -> VerificationReport:
    """
    Replay all events and verify that EVERY step's reconstructed hash
    matches the stored state_after_hash.

    Args:
        events: Chronologically ordered list of SystemicEvents.

    Returns:
        VerificationReport with pass/fail status and failure details.
    """
    report = VerificationReport()
    report.total_events = len(events)

    state = _genesis_state()

    for event in events:
        try:
            state = reduce_state(state, event)
            report.verified_events += 1
        except ReplayHashMismatch as e:
            report.passed = False
            report.failures.append(e)

    return report


def verify_final_state(events: List[SystemicEvent]) -> bool:
    """
    Quick check: only verify that the final reconstructed state hash
    matches the last event's state_after_hash.

    This is faster but less thorough than verify_integrity.
    """
    state = _genesis_state()

    for event in events:
        state = reduce_state(state, event)

    if not events:
        return True

    final_hash = stable_hash(state)
    return final_hash == events[-1].state_after_hash


def verify_experiment(experiment: dict, events: List[SystemicEvent]) -> List[str]:
    """Verify events match the experiment manifest (I10). Returns list of violations."""
    violations = []
    if not events:
        return violations

    for ev in events:
        if ev.experiment_id and ev.experiment_id != experiment["experiment_id"]:
            violations.append(
                f"Event {ev.event_id} has experiment_id {ev.experiment_id}, "
                f"expected {experiment['experiment_id']}"
            )

    actual_count = len(events)
    expected_count = experiment.get("event_count", 0)
    if actual_count != expected_count:
        violations.append(
            f"Event count mismatch: {actual_count} events in log, "
            f"{expected_count} in manifest"
        )

    return violations

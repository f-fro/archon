"""
Research Invariants for Archon Observatory.
These are absolute rules that must never be violated.
Each invariant is implemented as a runtime assertion that can be called
against live or replayed system state.
"""

import sqlite3
from typing import Any, Dict, List, Optional

from archon.determinism import canonical_json
from archon.core.events.hashing import validate_hash_format, compute_state_hash


def invariant_1_event_sovereignty(
    event_log: List[Dict[str, Any]],
    computed_state: Dict[str, Any],
    claimed_final_hash: str,
) -> bool:
    """The event log is the sole source of truth.
    S(t) = Replay(E0 -> Et) must hold for any t.
    """
    actual_hash = compute_state_hash(computed_state)
    return actual_hash == claimed_final_hash


def invariant_2_deterministic_replay(
    event_log: List[Dict[str, Any]],
    seed: int,
    policy_set: Any,
    replay_fn_1,
    replay_fn_2,
) -> bool:
    """Identical inputs produce bit-identical state transitions."""
    state_1 = replay_fn_1(event_log, seed, policy_set)
    state_2 = replay_fn_2(event_log, seed, policy_set)
    return canonical_json(state_1) == canonical_json(state_2)


def invariant_3_governance_mediation(event: Dict[str, Any]) -> bool:
    """Every committed event must carry a governance decision.
    No state transition bypasses governance evaluation.
    """
    decision = event.get("governance_decision") or event.get("governance", {}).get("decision")
    return decision is not None and isinstance(decision, str) and len(decision) > 0


def invariant_4_causal_traceability(event: Dict[str, Any]) -> bool:
    """Every event must have trace_id and causal_parent_ids."""
    trace_id = event.get("trace_id")
    parents = event.get("causal_parent_ids")
    if not isinstance(trace_id, str) or len(trace_id) == 0:
        return False
    if not isinstance(parents, list) or len(parents) == 0:
        return False
    return all(isinstance(p, str) for p in parents)


def invariant_5_immutability(db_path: str) -> bool:
    """Committed events are immutable — enforce at DB level."""
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        triggers = {row[0] for row in cursor.fetchall()}
        conn.close()
        return "prevent_update" in triggers and "prevent_delete" in triggers
    except Exception:
        return False


def invariant_6_checksum_consistency(
    original_hash: str, replayed_hash: str
) -> bool:
    """state_after_hash(replayed) == state_after_hash(original)."""
    return original_hash == replayed_hash


def invariant_7_policy_versioning(governance_decision: Dict[str, Any]) -> bool:
    """Each governance decision links to a policy version and hash."""
    version = governance_decision.get("policy_version")
    hash_val = governance_decision.get("policy_hash")
    if not isinstance(version, str) or len(version) == 0:
        return False
    return validate_hash_format(hash_val) if isinstance(hash_val, str) else False


def invariant_8_observability_completeness(
    actions: List[Dict[str, Any]], events: List[Dict[str, Any]]
) -> bool:
    """Every materially relevant action must have a corresponding event."""
    action_keys = {(a.get("step"), a.get("agent_id"), a.get("action_type")) for a in actions}
    event_keys = {(e.get("step"), e.get("agent_id"), e.get("action_type")) for e in events}
    return action_keys.issubset(event_keys)


def invariant_9_explicit_intervention(intervention_event: Dict[str, Any]) -> bool:
    """Any intervention must be logged, replayable, and attributable."""
    required = {"trace_id", "timestamp", "agent_id", "event_id", "step"}
    if not required.issubset(intervention_event.keys()):
        return False
    action_type = intervention_event.get("action_type", "")
    return action_type in ("INTERVENE", "OVERRIDE", "CORRECT", "HALT", "RESUME")


def invariant_10_experiment_reproducibility(config: Dict[str, Any]) -> bool:
    """Each experiment must carry seed, versions, and expected checksums."""
    required = {"seed", "runtime_version", "schema_version", "policy_version"}
    if not required.issubset(config.keys()):
        return False
    if not isinstance(config["seed"], int):
        return False
    if "event_count" in config and not isinstance(config["event_count"], int):
        return False
    return True


def validate_all_invariants(**kwargs) -> List[str]:
    """Run all invariants against provided context.
    Returns a list of violated invariant names (empty = all pass).
    """
    violations = []

    if kwargs.get("event_log") is not None and kwargs.get("computed_state") is not None and kwargs.get("claimed_final_hash") is not None:
        if not invariant_1_event_sovereignty(
            kwargs["event_log"], kwargs["computed_state"], kwargs["claimed_final_hash"]
        ):
            violations.append("I1: Event Sovereignty")

    if kwargs.get("replay_args") is not None:
        args = kwargs["replay_args"]
        if not invariant_2_deterministic_replay(*args):
            violations.append("I2: Deterministic Replay")

    if kwargs.get("event") is not None:
        if not invariant_3_governance_mediation(kwargs["event"]):
            violations.append("I3: Governance Mediation")
        if not invariant_4_causal_traceability(kwargs["event"]):
            violations.append("I4: Causal Traceability")

    if kwargs.get("db_path") is not None:
        if not invariant_5_immutability(kwargs["db_path"]):
            violations.append("I5: Immutability")

    if kwargs.get("hashes") is not None:
        h = kwargs["hashes"]
        if not invariant_6_checksum_consistency(h[0], h[1]):
            violations.append("I6: Checksum Consistency")

    if kwargs.get("governance_decision") is not None:
        if not invariant_7_policy_versioning(kwargs["governance_decision"]):
            violations.append("I7: Policy Versioning")

    if kwargs.get("actions") is not None and kwargs.get("events") is not None:
        if not invariant_8_observability_completeness(kwargs["actions"], kwargs["events"]):
            violations.append("I8: Observability Completeness")

    if kwargs.get("intervention_event") is not None:
        if not invariant_9_explicit_intervention(kwargs["intervention_event"]):
            violations.append("I9: Explicit Intervention")

    if kwargs.get("experiment_config") is not None:
        if not invariant_10_experiment_reproducibility(kwargs["experiment_config"]):
            violations.append("I10: Experiment Reproducibility")

    return violations

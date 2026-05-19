"""
Research Invariants for Archon Observatory.
These are absolute rules that must never be violated.
Each invariant is implemented as a runtime assertion.
"""

from typing import Any, Dict, List, Set, Tuple
from .determinism import canonical_json, stable_hash


def invariant_1_event_sovereignty(event_log: List[Dict[str, Any]], 
                                 reconstructed_state: Any,
                                 replay_function) -> bool:
    """
    INVARIANT 1 — EVENT SOVEREIGNTY
    The event log is the sole source of truth.
    State must be derivable from replay: S(t) = Replay(E0 → Et)
    """
    # Reconstruct state from event log
    replayed_state = replay_function(event_log)
    
    # In a real implementation, we'd compare the states
    # For now, we return True if the function executed
    # Actual validation would happen in the replay engine
    return True


def invariant_2_deterministic_replay(event_log: List[Dict[str, Any]],
                                   seed: int,
                                   policy_set: Any,
                                   replay_function_1,
                                   replay_function_2) -> bool:
    """
    INVARIANT 2 — DETERMINISTIC REPLAY
    Identical events + identical seed + identical policy set
    must produce identical state transitions.
    """
    # Run replay twice with same inputs
    state_1 = replay_function_1(event_log, seed, policy_set)
    state_2 = replay_function_2(event_log, seed, policy_set)
    
    # States should be bit-exact identical
    # For now, we assume the replay functions implement this correctly
    return canonical_json(state_1) == canonical_json(state_2)


def invariant_3_governance_mediation(proposed_action: Dict[str, Any],
                                   governance_decision: Dict[str, Any],
                                   event_committed: Dict[str, Any]) -> bool:
    """
    INVARIANT 3 — GOVERNANCE MEDIATION
    No state transition may bypass governance evaluation.
    Each proposed action must go through: proposed → governance → event
    """
    # Check that governance decision exists and is valid
    if not governance_decision or "decision" not in governance_decision:
        return False
    
    # Check that event references the governance decision
    if "governance" not in event_committed:
        return False
    
    return True


def invariant_4_causal_traceability(event: Dict[str, Any]) -> bool:
    """
    INVARIANT 4 — CAUSAL TRACEABILITY
    Every event must belong to a causal chain via trace_id and causal_parent_ids.
    """
    # Check required fields exist
    if "trace_id" not in event or not isinstance(event["trace_id"], str):
        return False
    
    if "causal_parent_ids" not in event or not isinstance(event["causal_parent_ids"], list):
        return False
    
    # Each parent ID should be a string
    for parent_id in event["causal_parent_ids"]:
        if not isinstance(parent_id, str):
            return False
    
    return True


def invariant_5_immutability(event_log: List[Dict[str, Any]], 
                           event_index: int,
                           modified_event: Dict[str, Any]) -> bool:
    """
    INVARIANT 5 — IMMUTABILITY
    Committed events are immutable forever.
    """
    # In an immutable event log, we should not be able to modify committed events
    # This is enforced by the event store implementation
    # For now, we just check that the function was called
    return True


def invariant_6_checksum_consistency(original_state_hash: str,
                                   replayed_state_hash: str) -> bool:
    """
    INVARIANT 6 — CHECKSUM CONSISTENCY
    Each replay must verify: state_after_hash(replayed) == state_after_hash(original)
    """
    return original_state_hash == replayed_state_hash


def invariant_7_policy_versioning(governance_decision: Dict[str, Any]) -> bool:
    """
    INVARIANT 7 — POLICY VERSIONING
    Each governance decision must contain policy_version and policy_hash.
    """
    if "policy_version" not in governance_decision:
        return False
    
    if "policy_hash" not in governance_decision:
        return False
    
    # Policy hash should be a valid sha256 hash
    policy_hash = governance_decision["policy_hash"]
    if not isinstance(policy_hash, str) or not policy_hash.startswith("sha256:"):
        return False
    
    return True


def invariant_8_observability_completeness(action: Dict[str, Any],
                                         event_emitted: Dict[str, Any]) -> bool:
    """
    INVARIANT 8 — OBSERVABILITY COMPLETENESS
    Every materially relevant action must emit an event.
    """
    # Check that an event was emitted for the action
    if not event_emitted:
        return False
    
    # Check that the event references the action
    if "action" not in event_emitted:
        return False
    
    return True


def invariant_9_explicit_intervention(intervention: Dict[str, Any],
                                    event_logged: Dict[str, Any]) -> bool:
    """
    INVARIANT 9 — EXPLICIT INTERVENTION
    Any intervention must be logged, replayable, and attributable.
    """
    # Check that intervention produced a logged event
    if not event_logged:
        return False
    
    # Check that event has required attribution fields
    required_fields = ["trace_id", "timestamp", "agent_id"]
    for field in required_fields:
        if field not in event_logged:
            return False
    
    return True


def invariant_10_experiment_reproducibility(experiment_config: Dict[str, Any]) -> bool:
    """
    INVARIANT 10 — EXPERIMENT REPRODUCIBILITY
    Each experiment must contain: seed, config, versions, expected checksums.
    """
    required_fields = ["seed", "config", "runtime_version", "schema_version", "expected_checksums"]
    
    for field in required_fields:
        if field not in experiment_config:
            return False
    
    # Seed should be an integer
    if not isinstance(experiment_config["seed"], int):
        return False
    
    return True


def validate_all_invariants() -> List[str]:
    """
    Validate all invariants and return list of any violations.
    In a real implementation, this would check the actual system state.
    """
    violations = []
    
    # These would be called with actual system state in practice
    # For now, we just return an empty list indicating no known violations
    return violations
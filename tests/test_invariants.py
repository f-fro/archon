"""
Tests for all 10 Research Invariants.
Each invariant is tested in isolation and, where applicable, against the live system.
"""

import gc, os, sqlite3, tempfile
from datetime import datetime, timezone

from archon.invariants import (
    invariant_1_event_sovereignty,
    invariant_2_deterministic_replay,
    invariant_3_governance_mediation,
    invariant_4_causal_traceability,
    invariant_5_immutability,
    invariant_6_checksum_consistency,
    invariant_7_policy_versioning,
    invariant_8_observability_completeness,
    invariant_9_explicit_intervention,
    invariant_10_experiment_reproducibility,
    validate_all_invariants,
)
from archon.core.events.hashing import compute_state_hash


# ============================================================
# I1: Event Sovereignty
# ============================================================

def test_i1_sovereignty_matching_hash():
    state = {"agents": {"alice": {"balance": 100}}, "step": 5}
    h = compute_state_hash(state)
    assert invariant_1_event_sovereignty([], state, h)

def test_i1_sovereignty_mismatch():
    state = {"agents": {}, "step": 0}
    assert not invariant_1_event_sovereignty([], state, "sha256:" + "f" * 64)


# ============================================================
# I2: Deterministic Replay
# ============================================================

def _identity_replay(log, seed, policy):
    return {}

def test_i2_deterministic_replay_identity():
    assert invariant_2_deterministic_replay([], 42, None, _identity_replay, _identity_replay)

def _count_replay(log, seed, policy):
    return {"n": len(log), "seed": seed}

def test_i2_deterministic_replay_fixed():
    log = [{"step": 1}, {"step": 2}]
    assert invariant_2_deterministic_replay(log, 42, None, _count_replay, _count_replay)


# ============================================================
# I3: Governance Mediation
# ============================================================

def test_i3_governance_mediation_present():
    assert invariant_3_governance_mediation({"governance_decision": "ALLOW"})
    assert invariant_3_governance_mediation({"governance_decision": "DENY"})

def test_i3_governance_mediation_missing():
    assert not invariant_3_governance_mediation({})
    assert not invariant_3_governance_mediation({"governance_decision": ""})

def test_i3_governance_mediation_legacy_key():
    assert invariant_3_governance_mediation({"governance": {"decision": "THROTTLE"}})


# ============================================================
# I4: Causal Traceability
# ============================================================

def test_i4_causal_traceability_valid():
    e = {"trace_id": "tr_1", "causal_parent_ids": ["_ROOT_"]}
    assert invariant_4_causal_traceability(e)

def test_i4_causal_traceability_multiple_parents():
    e = {"trace_id": "tr_1", "causal_parent_ids": ["evt_a", "evt_b"]}
    assert invariant_4_causal_traceability(e)

def test_i4_causal_traceability_missing():
    assert not invariant_4_causal_traceability({})
    assert not invariant_4_causal_traceability({"trace_id": "t"})
    assert not invariant_4_causal_traceability({"trace_id": "", "causal_parent_ids": ["_ROOT_"]})


# ============================================================
# I5: Immutability
# ============================================================

def test_i5_immutability_triggers_exist():
    from archon.core.events.store import EventStore
    from archon.core.events.models import GenesisEvent
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())
        gc.collect()
        assert invariant_5_immutability(db)
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass

def test_i5_immutability_no_triggers():
    db = tempfile.mktemp(suffix=".sqlite")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE events (id INT)")
    conn.close()
    assert not invariant_5_immutability(db)
    os.unlink(db)


# ============================================================
# I6: Checksum Consistency
# ============================================================

def test_i6_checksum_consistency_match():
    assert invariant_6_checksum_consistency("sha256:abc", "sha256:abc")

def test_i6_checksum_consistency_mismatch():
    assert not invariant_6_checksum_consistency("sha256:abc", "sha256:def")


# ============================================================
# I7: Policy Versioning
# ============================================================

VALID_HASH = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

def test_i7_policy_versioning_valid():
    d = {"policy_version": "policy_v1", "policy_hash": VALID_HASH}
    assert invariant_7_policy_versioning(d)

def test_i7_policy_versioning_missing():
    assert not invariant_7_policy_versioning({})
    assert not invariant_7_policy_versioning({"policy_version": "v1"})
    assert not invariant_7_policy_versioning({"policy_hash": VALID_HASH})

def test_i7_policy_versioning_bad_hash():
    assert not invariant_7_policy_versioning({"policy_version": "v1", "policy_hash": "sha256:xx"})


# ============================================================
# I8: Observability Completeness
# ============================================================

def test_i8_observability_completeness_all_covered():
    actions = [{"step": 1, "agent_id": "a", "action_type": "MINT"}]
    events = [{"step": 1, "agent_id": "a", "action_type": "MINT"}]
    assert invariant_8_observability_completeness(actions, events)

def test_i8_observability_completeness_missing():
    actions = [{"step": 1, "agent_id": "a", "action_type": "MINT"}]
    events = []
    assert not invariant_8_observability_completeness(actions, events)


# ============================================================
# I9: Explicit Intervention
# ============================================================

def test_i9_explicit_intervention_valid():
    e = {
        "event_id": "evt_001", "step": 10, "trace_id": "tr_1",
        "timestamp": "2026-01-01T00:00:00", "agent_id": "admin",
        "action_type": "INTERVENE",
    }
    assert invariant_9_explicit_intervention(e)
    assert invariant_9_explicit_intervention({**e, "action_type": "HALT"})
    assert invariant_9_explicit_intervention({**e, "action_type": "RESUME"})

def test_i9_explicit_intervention_invalid():
    e = {
        "event_id": "evt_001", "step": 10, "trace_id": "tr_1",
        "timestamp": "2026-01-01T00:00:00", "agent_id": "admin",
        "action_type": "MINT",
    }
    assert not invariant_9_explicit_intervention(e)
    assert not invariant_9_explicit_intervention({})


# ============================================================
# I10: Experiment Reproducibility
# ============================================================

def test_i10_experiment_reproducibility_valid():
    config = {
        "seed": 1729,
        "runtime_version": "0.1.0",
        "schema_version": "1.0",
        "policy_version": "policy_v1",
        "expected_checksums": {},
    }
    assert invariant_10_experiment_reproducibility(config)

def test_i10_experiment_reproducibility_missing():
    assert not invariant_10_experiment_reproducibility({})
    assert not invariant_10_experiment_reproducibility({"seed": "not_an_int", "runtime_version": "0.1.0", "schema_version": "1.0", "policy_version": "v1"})


# ============================================================
# Integration: validate_all_invariants
# ============================================================

def test_validate_all_invariants_passes_with_nothing():
    assert validate_all_invariants() == []


# ============================================================
# Integration: invariants on a real simulation run
# ============================================================

def test_invariants_on_live_simulation():
    from archon.cli import cmd_run, build_parser
    from archon.core.events.store import EventStore
    import gc

    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(["run", "--steps", "3", "--seed", "7", "--db", db, "--no-verify", "--agents", "alice"])
        cmd_run(args)
        gc.collect()

        store = EventStore(db)
        events = store.get_events_range(0, 100)

        # I3: every event must have governance_decision
        for ev in events:
            assert invariant_3_governance_mediation({"governance_decision": ev.governance_decision}), f"I3 failed at step {ev.step}"
            assert invariant_4_causal_traceability({"trace_id": ev.trace_id, "causal_parent_ids": ev.causal_parent_ids}), f"I4 failed at step {ev.step}"

        # I5: immutability triggers present
        assert invariant_5_immutability(db), "I5 failed"

        # I4: genesis has trace_id and parents
        genesis = events[0]
        assert invariant_4_causal_traceability({"trace_id": genesis.trace_id, "causal_parent_ids": genesis.causal_parent_ids}), "I4 failed on genesis"

    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass

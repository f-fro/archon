"""
Full Replay Integrity Suite (Layer 2).
Tests end-to-end: create events → store → replay → verify.
"""

import copy
import gc
import os
import tempfile

from archon.determinism import stable_hash
from archon.core.events.store import append_event, EventStore
from archon.core.events.models import GenesisEvent
from archon.core.replay import (
    ReplayEngine,
    verify_integrity,
    verify_final_state,
    ReplayHashMismatch,
    InvalidTransition,
)


def _cleanup(db):
    gc.collect()
    try:
        os.unlink(db)
    except PermissionError:
        pass


# ============================================================
# Helper: append a simple event through the full pipeline
# ============================================================
def _append(store, step, agent, action_type, action_params, state_before, state_after,
            db_path, parents=None, policy_hash=None):
    """Thin wrapper around append_event for test brevity."""
    if policy_hash is None:
        policy_hash = "sha256:" + "0" * 64
    return append_event(
        proposed_action={
            "agent_id": agent,
            "action_type": action_type,
            "action_params": action_params,
            "step": step,
            "trace_id": f"tr_{step}",
            "causal_parent_ids": parents or ["_ROOT_"],
        },
        governance_decision={
            "decision": "ALLOW",
            "policy_version": "v1",
            "policy_hash": policy_hash,
            "reason": "test",
        },
        state_before=state_before,
        state_after=state_after,
        db_path=db_path,
    )


# ============================================================
# Test 1: Full replay — end-to-end
# ============================================================
def test_full_replay_ends_to_end():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        s2 = {"step": 2, "agents": {"alice": {"balance": 50.0, "status": "ACTIVE"},
                                     "bob": {"balance": 50.0, "status": "ACTIVE"}},
              "system": {"event_count": 2}}

        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)
        _append(store, 2, "alice", "TRANSFER", {"target": "bob", "amount": 50.0},
                s1, s2, db)

        # Replay
        engine = ReplayEngine(store)
        state = engine.full_replay()

        assert state["step"] == 2
        assert state["agents"]["alice"]["balance"] == 50.0
        assert state["agents"]["bob"]["balance"] == 50.0
        assert state["system"]["event_count"] == 2
    finally:
        _cleanup(db)


# ============================================================
# Test 2: replay_until specific step
# ============================================================
def test_replay_until_step():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        s2 = {"step": 2, "agents": {"alice": {"balance": 50.0, "status": "ACTIVE"},
                                     "bob": {"balance": 50.0, "status": "ACTIVE"}},
              "system": {"event_count": 2}}

        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)
        _append(store, 2, "alice", "TRANSFER", {"target": "bob", "amount": 50.0},
                s1, s2, db)

        engine = ReplayEngine(store)
        state_at_1 = engine.replay_until(1)

        assert state_at_1["step"] == 1
        assert state_at_1["agents"]["alice"]["balance"] == 100.0
        assert "bob" not in state_at_1["agents"]
        assert state_at_1["system"]["event_count"] == 1
    finally:
        _cleanup(db)


# ============================================================
# Test 3: verify_integrity — all events match
# ============================================================
def test_verify_integrity_passes():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)

        events = store.get_events_range(1, 100)
        report = verify_integrity(events)
        assert report.passed
    finally:
        _cleanup(db)


# ============================================================
# Test 4: verify_final_state — quick check
# ============================================================
def test_verify_final_state():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)

        events = store.get_events_range(1, 100)
        assert verify_final_state(events)
    finally:
        _cleanup(db)


# ============================================================
# Test 5: Deterministic across multiple cold runs
# ============================================================
def test_replay_deterministic_cold_runs():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        # Build state incrementally so state_before/state_after hashes are correct
        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        current_balance = 0.0

        for i in range(5):
            step = i + 1
            amount = 100.0 + i
            current_balance += amount
            new_state = {
                "step": step,
                "agents": {"alice": {"balance": current_balance, "status": "ACTIVE"}},
                "system": {"event_count": i + 1},
            }
            _append(store, step, "alice", "MINT", {"amount": amount},
                    state, new_state, db)
            state = new_state

        # Run 1
        engine1 = ReplayEngine(store)
        state1 = engine1.full_replay()

        # Simulate cold restart: new engine instance
        store2 = EventStore(db)
        engine2 = ReplayEngine(store2)
        state2 = engine2.full_replay()

        assert stable_hash(state1) == stable_hash(state2), \
            "Cold restart produced different state"
    finally:
        _cleanup(db)


# ============================================================
# Test 6: Hash mismatch detection
# ============================================================
def test_verifier_detects_corruption():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)

        events = store.get_events_range(1, 100)

        # Corrupt the state_after_hash (bypass frozen model via object.__setattr__)
        corrupted = copy.deepcopy(events[0])
        object.__setattr__(corrupted, 'state_after_hash', "sha256:" + "f" * 64)

        report = verify_integrity([corrupted])
        assert not report.passed
        assert len(report.failures) == 1
    finally:
        _cleanup(db)


# ============================================================
# Test 7: Multi-event sequence with all action types
# ============================================================
def test_multi_event_sequence():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 500.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        s2 = {"step": 2,
              "agents": {"alice": {"balance": 500.0, "status": "ACTIVE"},
                         "bob": {"balance": 200.0, "status": "ACTIVE"}},
              "system": {"event_count": 2}}
        s3 = {"step": 3,
              "agents": {"alice": {"balance": 300.0, "status": "ACTIVE"},
                         "bob": {"balance": 400.0, "status": "ACTIVE"}},
              "system": {"event_count": 3}}
        s4 = {"step": 4,
              "agents": {"alice": {"balance": 300.0, "status": "FROZEN"},
                         "bob": {"balance": 400.0, "status": "ACTIVE"}},
              "system": {"event_count": 4}}

        _append(store, 1, "alice", "MINT", {"amount": 500.0}, s0, s1, db)
        _append(store, 2, "bob", "MINT", {"amount": 200.0}, s1, s2, db)
        _append(store, 3, "alice", "TRANSFER", {"target": "bob", "amount": 200.0},
                s2, s3, db)
        _append(store, 4, "alice", "FREEZE_AGENT", {}, s3, s4, db)

        events = store.get_events_range(1, 100)
        report = verify_integrity(events)
        assert report.passed

        # Final state must match
        engine = ReplayEngine(store)
        final = engine.full_replay()
        assert final["agents"]["alice"]["status"] == "FROZEN"
        assert final["agents"]["bob"]["balance"] == 400.0
        assert final["system"]["event_count"] == 4
    finally:
        _cleanup(db)


# ============================================================
# Test 8: 1000 cold runs (determinism stress test)
# ============================================================
def test_1000_cold_runs():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        s0 = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        s1 = {"step": 1, "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        s2 = {"step": 2, "agents": {"alice": {"balance": 50.0, "status": "ACTIVE"},
                                     "bob": {"balance": 50.0, "status": "ACTIVE"}},
              "system": {"event_count": 2}}

        _append(store, 1, "alice", "MINT", {"amount": 100.0}, s0, s1, db)
        _append(store, 2, "alice", "TRANSFER", {"target": "bob", "amount": 50.0},
                s1, s2, db)

        # 1000 cold restart replays
        first_hash = None
        for i in range(1000):
            s = EventStore(db)
            eng = ReplayEngine(s)
            state = eng.full_replay()
            h = stable_hash(state)
            if i == 0:
                first_hash = h
            else:
                assert h == first_hash, f"Mismatch at run {i}"
    finally:
        _cleanup(db)

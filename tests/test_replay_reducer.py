"""
Tests for the State Reducer (Layer 2).
Reducer must be a pure function — tested exhaustively BEFORE engine.py.
"""

import copy
from datetime import datetime, timezone

from archon.determinism import stable_hash
from archon.core.events.models import SystemicEvent
from archon.core.replay.state_reducer import reduce_state, _genesis_state
from archon.core.replay.exceptions import InvalidTransition, ReplayHashMismatch


def _make_event(
    step: int,
    agent_id: str,
    action_type: str,
    action_params: dict,
    state_before: dict,
    state_after: dict,
    event_id: str = None,
) -> SystemicEvent:
    """Helper to create a SystemicEvent with deterministic hashes."""
    sb_hash = stable_hash(state_before)
    sa_hash = stable_hash(state_after)
    if event_id is None:
        event_id = f"evt_sha256:{'0'*64}"
    return SystemicEvent(
        event_id=event_id,
        event_version="1.0",
        timestamp=datetime.fromtimestamp(step, tz=timezone.utc),
        step=step,
        trace_id=f"tr_{step}",
        causal_parent_ids=["_ROOT_"],
        agent_id=agent_id,
        action_type=action_type,
        action_params=action_params,
        governance_decision="ALLOW",
        policy_version="v1",
        policy_hash="sha256:" + "0" * 64,
        reason="test",
        latency_ms=0,
        risk_snapshot_ref=None,
        state_before_hash=sb_hash,
        state_after_hash=sa_hash,
    )


# ============================================================
# Test 1: TRANSFER
# ============================================================
def test_transfer_reducer():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 100.0, "status": "ACTIVE"},
            "bob": {"balance": 50.0, "status": "ACTIVE"},
        },
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {
            "alice": {"balance": 70.0, "status": "ACTIVE"},
            "bob": {"balance": 80.0, "status": "ACTIVE"},
        },
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "TRANSFER",
                        {"target": "bob", "amount": 30.0},
                        prev, after)

    result = reduce_state(prev, event)

    assert result["step"] == 1
    assert result["agents"]["alice"]["balance"] == 70.0
    assert result["agents"]["bob"]["balance"] == 80.0
    assert result["system"]["event_count"] == 1


# ============================================================
# Test 2: MINT
# ============================================================
def test_mint_reducer():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 100.0, "status": "ACTIVE"},
        },
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {
            "alice": {"balance": 200.0, "status": "ACTIVE"},
        },
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "MINT",
                        {"amount": 100.0},
                        prev, after)

    result = reduce_state(prev, event)
    assert result["agents"]["alice"]["balance"] == 200.0
    assert result["system"]["event_count"] == 1


# ============================================================
# Test 3: FREEZE_AGENT
# ============================================================
def test_freeze_agent_reducer():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 100.0, "status": "ACTIVE"},
        },
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {
            "alice": {"balance": 100.0, "status": "FROZEN"},
        },
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "FREEZE_AGENT", {},
                        prev, after)

    result = reduce_state(prev, event)
    assert result["agents"]["alice"]["status"] == "FROZEN"


# ============================================================
# Test 4: Reducer is pure (no input mutation)
# ============================================================
def test_reducer_is_pure():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    before_hash = stable_hash(prev)
    before_deep = copy.deepcopy(prev)

    after = {
        "step": 1,
        "agents": {"alice": {"balance": 200.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "MINT", {"amount": 100.0}, prev, after)

    reduce_state(prev, event)

    # prev must be byte-identical
    assert stable_hash(prev) == before_hash
    assert prev == before_deep


# ============================================================
# Test 5: Same input → same output
# ============================================================
def test_same_input_same_output():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {"alice": {"balance": 200.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "MINT", {"amount": 100.0}, prev, after)

    r1 = reduce_state(prev, event)
    r2 = reduce_state(prev, event)

    assert stable_hash(r1) == stable_hash(r2)


# ============================================================
# Test 6: Hash matches event.state_after_hash
# ============================================================
def test_hash_matches_event():
    prev = {
        "step": 0,
        "agents": {"bob": {"balance": 0.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {"bob": {"balance": 500.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "bob", "MINT", {"amount": 500.0}, prev, after)

    result = reduce_state(prev, event)

    # The reducer itself verifies this, but double-check externally
    assert stable_hash(result) == event.state_after_hash


# ============================================================
# Test 7: Event ordering does not affect individual reduce
# ============================================================
def test_event_ordering_deterministic():
    prev = {
        "step": 0,
        "agents": {"x": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {"x": {"balance": 90.0, "status": "ACTIVE"},
                   "y": {"balance": 10.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "x", "TRANSFER",
                        {"target": "y", "amount": 10.0},
                        prev, after)

    r1 = reduce_state(prev, event)
    r2 = reduce_state(prev, event)
    assert r1 == r2


# ============================================================
# Test 8: Rejects invalid transitions
# ============================================================
def test_reducer_rejects_invalid_transition():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 10.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }

    # Transfer with insufficient balance
    after_insufficient = {
        "step": 1,
        "agents": {"alice": {"balance": 10.0, "status": "ACTIVE"},
                   "bob": {"balance": 0.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event_bad = _make_event(1, "alice", "TRANSFER",
                            {"target": "bob", "amount": 999.0},
                            prev, after_insufficient)
    try:
        reduce_state(prev, event_bad)
        assert False, "Should have raised InvalidTransition"
    except InvalidTransition:
        pass

    # Freeze unknown agent
    after_unknown = {
        "step": 1,
        "agents": {"alice": {"balance": 10.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event_unknown = _make_event(1, "ghost", "FREEZE_AGENT", {},
                                prev, after_unknown)
    try:
        reduce_state(prev, event_unknown)
        assert False, "Should have raised InvalidTransition for unknown agent"
    except InvalidTransition:
        pass


# ============================================================
# Test 9: Genesis state is deterministic
# ============================================================
def test_genesis_state_is_deterministic():
    g1 = _genesis_state()
    g2 = _genesis_state()
    assert g1 == g2
    assert stable_hash(g1) == stable_hash(g2)


# ============================================================
# Test 10: Transfer auto-creates recipient if missing
# ============================================================
def test_transfer_creates_recipient():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 50.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {"alice": {"balance": 0.0, "status": "ACTIVE"},
                   "bob": {"balance": 50.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "TRANSFER",
                        {"target": "bob", "amount": 50.0},
                        prev, after)
    result = reduce_state(prev, event)
    assert result["agents"]["bob"]["balance"] == 50.0
    assert result["agents"]["bob"]["status"] == "ACTIVE"


# ============================================================
# Test 11: Frozen agent cannot transfer
# ============================================================
def test_frozen_agent_cannot_transfer():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 100.0, "status": "FROZEN"}},
        "system": {"event_count": 0},
    }
    # Even if state_after says it happened, reducer should reject
    after = {
        "step": 1,
        "agents": {"alice": {"balance": 100.0, "status": "FROZEN"},
                   "bob": {"balance": 0.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(1, "alice", "TRANSFER",
                        {"target": "bob", "amount": 10.0},
                        prev, after)
    try:
        reduce_state(prev, event)
        assert False, "Frozen agent should not transfer"
    except InvalidTransition:
        pass


# ============================================================
# Test 12: DENY event — semantic state unchanged, metadata advances
# ============================================================
def test_deny_event_hash():
    """DENY: state_before_hash != state_after_hash (metadata changed)."""
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    # Semantic state unchanged, but step/event_count advance
    after = {
        "step": 1,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(
        step=1, agent_id="alice", action_type="TRANSFER",
        action_params={"target": "bob", "amount": 999.0},
        state_before=prev, state_after=after,
    )
    # Manually set governance_decision to DENY
    object.__setattr__(event, 'governance_decision', 'DENY')

    result = reduce_state(prev, event)
    # Semantic state unchanged
    assert result["agents"]["alice"]["balance"] == 100.0
    # Metadata advanced
    assert result["step"] == 1
    assert result["system"]["event_count"] == 1


# ============================================================
# Test 13: FREEZE governance decision — same as DENY for reducer v0.1
# ============================================================
def test_freeze_governance_noop():
    prev = {
        "step": 0,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 0},
    }
    after = {
        "step": 1,
        "agents": {"alice": {"balance": 100.0, "status": "ACTIVE"}},
        "system": {"event_count": 1},
    }
    event = _make_event(
        step=1, agent_id="alice", action_type="TRANSFER",
        action_params={"target": "bob", "amount": 50.0},
        state_before=prev, state_after=after,
    )
    object.__setattr__(event, 'governance_decision', 'FREEZE')

    result = reduce_state(prev, event)
    assert result["agents"]["alice"]["balance"] == 100.0
    assert result["system"]["event_count"] == 1

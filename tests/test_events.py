"""
Tests for the event models in Archon Observatory.
"""

from archon.core.events.models import SystemicEvent, GenesisEvent


def test_genesis_event():
    """Test that GenesisEvent creates a valid genesis event."""
    genesis = GenesisEvent()
    
    # Check required fields
    assert genesis.event_id == "genesis"
    assert genesis.step == 0
    assert genesis.trace_id == "genesis"
    assert genesis.causal_parent_ids == ["_ROOT_"]
    assert genesis.agent_id == "system"
    assert genesis.action_type == "GENESIS"
    assert genesis.governance_decision == "ALLOW"
    assert genesis.policy_version == "genesis"
    assert genesis.policy_hash == "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert genesis.reason == "genesis"
    assert genesis.latency_ms == 0
    assert genesis.risk_snapshot_ref is None
    from archon.core.events.hashing import compute_state_hash
    assert genesis.state_before_hash == compute_state_hash({})
    assert genesis.state_after_hash == compute_state_hash(
        {"step": 0, "agents": {}, "system": {"event_count": 0}}
    )
    
    # Check that checksum is computed
    assert genesis.event_checksum.startswith("sha256:")
    assert len(genesis.event_checksum) == 71  # "sha256:" + 64 hex chars


def test_systemic_event_creation():
    """Test that SystemicEvent can be created with proper parameters."""
    # We need to provide event_id and timestamp because they no longer have default factories.
    # We'll use deterministic values for testing.
    event_id = "test_event_id"
    from datetime import datetime, timezone
    timestamp = datetime.fromtimestamp(0, tz=timezone.utc)
    
    event = SystemicEvent(
        event_id=event_id,
        event_version="1.0",
        timestamp=timestamp,
        step=1,
        trace_id='tr_001',
        causal_parent_ids=['genesis'],
        agent_id='agent_42',
        action_type='TRANSFER',
        action_params={'target': 'agent_99', 'amount': 500},
        governance_decision='ALLOW',
        policy_version='policy_v1',
        policy_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        reason='within_limits',
        latency_ms=3,
        risk_snapshot_ref=None,
        state_before_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        state_after_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    )
    
    # Check that fields are set correctly
    assert event.event_id == event_id
    assert event.step == 1
    assert event.trace_id == 'tr_001'
    assert event.causal_parent_ids == ['genesis']
    assert event.agent_id == 'agent_42'
    assert event.action_type == 'TRANSFER'
    assert event.action_params == {'target': 'agent_99', 'amount': 500}
    assert event.governance_decision == 'ALLOW'
    assert event.policy_version == 'policy_v1'
    assert event.policy_hash == 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    assert event.reason == 'within_limits'
    assert event.latency_ms == 3
    assert event.risk_snapshot_ref is None
    assert event.state_before_hash == 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    assert event.state_after_hash == 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    
    # Check that checksum is computed
    assert event.event_checksum.startswith("sha256:")
    assert len(event.event_checksum) == 71  # "sha256:" + 64 hex chars


def test_systemic_event_immutable():
    """Test that SystemicEvent is immutable (frozen)."""
    event_id = "test_event_id"
    from datetime import datetime, timezone
    timestamp = datetime.fromtimestamp(0, tz=timezone.utc)
    
    event = SystemicEvent(
        event_id=event_id,
        event_version="1.0",
        timestamp=timestamp,
        step=1,
        trace_id='tr_001',
        causal_parent_ids=['genesis'],
        agent_id='agent_42',
        action_type='TRANSFER',
        action_params={'target': 'agent_99', 'amount': 500},
        governance_decision='ALLOW',
        policy_version='policy_v1',
        policy_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        reason='within_limits',
        latency_ms=3,
        risk_snapshot_ref=None,
        state_before_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        state_after_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    )
    
    # Try to modify a field - should raise an exception
    try:
        event.step = 2
        assert False, "Should have raised an exception"
    except Exception:
        # Expected - model should be frozen
        pass


def test_systemic_event_serialization():
    """Test that SystemicEvent can be serialized and deserialized correctly."""
    event_id = "test_event_id"
    from datetime import datetime, timezone
    timestamp = datetime.fromtimestamp(0, tz=timezone.utc)
    
    original_event = SystemicEvent(
        event_id=event_id,
        event_version="1.0",
        timestamp=timestamp,
        step=1,
        trace_id='tr_001',
        causal_parent_ids=['genesis'],
        agent_id='agent_42',
        action_type='TRANSFER',
        action_params={'target': 'agent_99', 'amount': 500},
        governance_decision='ALLOW',
        policy_version='policy_v1',
        policy_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        reason='within_limits',
        latency_ms=3,
        risk_snapshot_ref=None,
        state_before_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        state_after_hash='sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    )
    
    # Serialize to JSON
    json_data = original_event.model_dump_json()
    
    # Deserialize from JSON
    parsed_event = SystemicEvent.model_validate_json(json_data)
    
    # Check that all fields match
    assert parsed_event.event_id == original_event.event_id
    assert parsed_event.step == original_event.step
    assert parsed_event.trace_id == original_event.trace_id
    assert parsed_event.causal_parent_ids == original_event.causal_parent_ids
    assert parsed_event.agent_id == original_event.agent_id
    assert parsed_event.action_type == original_event.action_type
    assert parsed_event.action_params == original_event.action_params
    assert parsed_event.governance_decision == original_event.governance_decision
    assert parsed_event.policy_version == original_event.policy_version
    assert parsed_event.policy_hash == original_event.policy_hash
    assert parsed_event.reason == original_event.reason
    assert parsed_event.latency_ms == original_event.latency_ms
    assert parsed_event.risk_snapshot_ref == original_event.risk_snapshot_ref
    assert parsed_event.state_before_hash == original_event.state_before_hash
    assert parsed_event.state_after_hash == original_event.state_after_hash
    assert parsed_event.event_checksum == original_event.event_checksum


# ============================================================
# Hash chain validation tests
# ============================================================

def _make_proposal(step, agent="a", parents=None):
    return {
        "agent_id": agent, "action_type": "MINT",
        "action_params": {"amount": 100},
        "step": step, "trace_id": f"tr_{step}",
        "causal_parent_ids": parents or ["_ROOT_"],
    }

VALID_HASH = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

def test_hash_chain_first_event_ok():
    import tempfile, gc, os
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        from archon.core.events.store import append_event
        ev = append_event(
            proposed_action=_make_proposal(1),
            governance_decision={"decision": "ALLOW", "policy_version": "v1", "policy_hash": VALID_HASH},
            state_before={},
            state_after={},
            db_path=db,
        )
        assert ev is not None
    finally:
        gc.collect()
        try: os.unlink(db)
        except PermissionError: pass

def test_hash_chain_mismatch_raises():
    import tempfile, gc, os
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        from archon.core.events.store import append_event
        from archon.core.events.hashing import compute_state_hash
        from archon.core.events.models import GenesisEvent
        from archon.core.events.store import EventStore

        store = EventStore(db)
        store.append_event(GenesisEvent(
            state_before_hash=compute_state_hash({}),
            state_after_hash=compute_state_hash({"step": 0, "agents": {}, "system": {"event_count": 0}}),
        ))

        import pytest
        with pytest.raises(ValueError, match="Hash chain broken"):
            append_event(
                proposed_action=_make_proposal(1),
                governance_decision={"decision": "ALLOW", "policy_version": "v1", "policy_hash": VALID_HASH},
                state_before={"bad": "state"},
                state_after={},
                db_path=db,
            )
    finally:
        gc.collect()
        try: os.unlink(db)
        except PermissionError: pass

def test_hash_chain_matches_ok():
    import tempfile, gc, os
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        from archon.core.events.store import append_event
        from archon.core.events.store import EventStore
        from archon.core.events.models import GenesisEvent
        from archon.core.events.hashing import compute_state_hash

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        store = EventStore(db)
        store.append_event(GenesisEvent(
            state_before_hash=compute_state_hash({}),
            state_after_hash=compute_state_hash(state),
        ))

        ev = append_event(
            proposed_action=_make_proposal(1),
            governance_decision={"decision": "ALLOW", "policy_version": "v1", "policy_hash": VALID_HASH},
            state_before=state,
            state_after={"step": 1, "agents": {"a": {"balance": 100}}, "system": {"event_count": 1}},
            db_path=db,
        )
        assert ev is not None
    finally:
        gc.collect()
        try: os.unlink(db)
        except PermissionError: pass
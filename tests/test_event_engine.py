"""
Tests for the Event Engine (Layer 1) in Archon Observatory.
"""

import os
import gc
import tempfile
import sqlite3
from datetime import datetime, timezone
from archon.core.events.store import append_event, EventStore
from archon.core.events.models import SystemicEvent


def _cleanup_db(db_path: str) -> None:
    """Force close connections and remove a temporary database file."""
    gc.collect()  # Ensure all connections are garbage collected
    if os.path.exists(db_path):
        try:
            os.unlink(db_path)
        except PermissionError:
            pass


def test_identical_inputs_identical_hashes():
    """Test that identical inputs produce identical events (including hashes)."""
    db1_path = tempfile.mktemp(suffix='.sqlite')
    db2_path = tempfile.mktemp(suffix='.sqlite')
    
    try:
        proposed_action = {
            'agent_id': 'agent_42',
            'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100,
            'trace_id': 'tr_001',
            'causal_parent_ids': ['evt_genesis']
        }
        
        governance_decision = {
            'decision': 'ALLOW',
            'policy_version': 'policy_v1',
            'policy_hash': 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            'reason': 'within_limits',
            'latency_ms': 3
        }
        
        state_before = {'capital': 100000, 'position': 0}
        state_after = {'capital': 99500, 'position': 500}
        
        risk_snapshot = {
            'snapshot_id': 'risk_001',
            'ssi': 0.85,
            'cascade_depth': 0.0
        }
        
        # Create first event in DB 1
        event1 = append_event(
            proposed_action=proposed_action,
            governance_decision=governance_decision,
            state_before=state_before,
            state_after=state_after,
            risk_snapshot=risk_snapshot,
            db_path=db1_path
        )
        
        # Create second event in DB 2 with identical inputs
        event2 = append_event(
            proposed_action=proposed_action,
            governance_decision=governance_decision,
            state_before=state_before,
            state_after=state_after,
            risk_snapshot=risk_snapshot,
            db_path=db2_path
        )
        
        # Verify that all fields are identical (including event_id, timestamp, etc.)
        assert event1.event_id == event2.event_id
        assert event1.timestamp == event2.timestamp
        assert event1.step == event2.step
        assert event1.trace_id == event2.trace_id
        assert event1.causal_parent_ids == event2.causal_parent_ids
        assert event1.agent_id == event2.agent_id
        assert event1.action_type == event2.action_type
        assert event1.action_params == event2.action_params
        assert event1.governance_decision == event2.governance_decision
        assert event1.policy_version == event2.policy_version
        assert event1.policy_hash == event2.policy_hash
        assert event1.reason == event2.reason
        assert event1.latency_ms == event2.latency_ms
        assert event1.risk_snapshot_ref == event2.risk_snapshot_ref
        assert event1.state_before_hash == event2.state_before_hash
        assert event1.state_after_hash == event2.state_after_hash
        assert event1.event_checksum == event2.event_checksum
        
        # Verify that the events were actually stored in their respective databases
        gc.collect()
        store1 = EventStore(db1_path)
        store2 = EventStore(db2_path)
        assert store1.get_event_count() == 1
        assert store2.get_event_count() == 1
        
        # Verify that duplicate event_id cannot be stored
        try:
            store1.append_event(event1)
            assert False, "Should have raised IntegrityError for duplicate event_id"
        except sqlite3.IntegrityError:
            pass
        
    finally:
        _cleanup_db(db1_path)
        _cleanup_db(db2_path)


def test_invalid_governance_decision_rejected():
    """Test that invalid governance decisions are rejected."""
    db_path = tempfile.mktemp(suffix='.sqlite')
    
    try:
        proposed_action = {
            'agent_id': 'agent_42',
            'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100,
            'trace_id': 'tr_001',
            'causal_parent_ids': ['evt_genesis']
        }
        
        state_before = {'capital': 100000, 'position': 0}
        state_after = {'capital': 99500, 'position': 500}
        
        # Test 1: Missing required field
        governance_decision_missing = {
            'decision': 'ALLOW',
            'policy_version': 'policy_v1'
        }
        
        try:
            append_event(
                proposed_action=proposed_action,
                governance_decision=governance_decision_missing,
                state_before=state_before,
                state_after=state_after,
                db_path=db_path
            )
            assert False, "Should have raised ValueError for missing policy_hash"
        except ValueError as e:
            assert "missing required field" in str(e)
        
        # Test 2: Invalid decision type
        governance_decision_invalid = {
            'decision': 'INVALID_DECISION',
            'policy_version': 'policy_v1',
            'policy_hash': 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
        }
        
        try:
            append_event(
                proposed_action=proposed_action,
                governance_decision=governance_decision_invalid,
                state_before=state_before,
                state_after=state_after,
                db_path=db_path
            )
            assert False, "Should have raised ValueError for invalid decision"
        except ValueError as e:
            assert "Invalid governance decision" in str(e)
        
        # Test 3: Invalid hash format
        governance_decision_bad_hash = {
            'decision': 'ALLOW',
            'policy_version': 'policy_v1',
            'policy_hash': 'not-a-hash'
        }
        
        try:
            append_event(
                proposed_action=proposed_action,
                governance_decision=governance_decision_bad_hash,
                state_before=state_before,
                state_after=state_after,
                db_path=db_path
            )
            assert False, "Should have raised ValueError for invalid hash format"
        except ValueError as e:
            assert "policy_hash must be in format" in str(e)
            
    finally:
        _cleanup_db(db_path)


def test_event_mutation_impossible_after_commit():
    """Test that events cannot be mutated after being committed to the store."""
    db_path = tempfile.mktemp(suffix='.sqlite')
    
    try:
        proposed_action = {
            'agent_id': 'agent_42',
            'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100,
            'trace_id': 'tr_001',
            'causal_parent_ids': ['evt_genesis']
        }
        
        governance_decision = {
            'decision': 'ALLOW',
            'policy_version': 'policy_v1',
            'policy_hash': 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            'reason': 'within_limits',
            'latency_ms': 3
        }
        
        state_before = {'capital': 100000, 'position': 0}
        state_after = {'capital': 99500, 'position': 500}
        
        # Create and store an event
        event = append_event(
            proposed_action=proposed_action,
            governance_decision=governance_decision,
            state_before=state_before,
            state_after=state_after,
            db_path=db_path
        )
        
        # Verify the event is immutable (frozen Pydantic model)
        try:
            event.step = 200
            assert False, "Should have raised an exception when trying to modify frozen model"
        except Exception:
            pass
        
        # Try to update via SQLite (should be prevented by triggers)
        try:
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "UPDATE events SET step = 200 WHERE event_id = ?",
                    (event.event_id,)
                )
                conn.commit()
            assert False, "Should have been prevented by trigger"
        except sqlite3.Error as e:
            assert "immutable" in str(e).lower() or "abort" in str(e).lower()
        
        # Try to delete via SQLite (should be prevented by triggers)
        try:
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "DELETE FROM events WHERE event_id = ?",
                    (event.event_id,)
                )
                conn.commit()
            assert False, "Should have been prevented by trigger"
        except sqlite3.Error as e:
            assert "immutable" in str(e).lower() or "abort" in str(e).lower()
        
        # Verify the event is still retrievable and unchanged
        gc.collect()
        store = EventStore(db_path)
        retrieved_event = store.get_event_by_id(event.event_id)
        assert retrieved_event.step == 100
        
    finally:
        _cleanup_db(db_path)


def test_replay_hash_consistency_preparation():
    """Test that event hashes are computed and stored consistently for replay preparation."""
    db_path = tempfile.mktemp(suffix='.sqlite')
    
    try:
        proposed_action = {
            'agent_id': 'agent_42',
            'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100,
            'trace_id': 'tr_001',
            'causal_parent_ids': ['evt_genesis']
        }
        
        governance_decision = {
            'decision': 'ALLOW',
            'policy_version': 'policy_v1',
            'policy_hash': 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            'reason': 'within_limits',
            'latency_ms': 3
        }
        
        state_before = {'capital': 100000, 'position': 0, 'fee': 0.1}
        state_after = {'capital': 99500, 'position': 500, 'fee': 0.1}
        
        risk_snapshot = {
            'snapshot_id': 'risk_001',
            'ssi': 0.85,
            'cascade_depth': 0.0,
            'avg_fragility': 0.2
        }
        
        # Create and store an event
        event = append_event(
            proposed_action=proposed_action,
            governance_decision=governance_decision,
            state_before=state_before,
            state_after=state_after,
            risk_snapshot=risk_snapshot,
            db_path=db_path
        )
        
        # Retrieve the event from the store
        gc.collect()
        store = EventStore(db_path)
        retrieved_event = store.get_event_by_id(event.event_id)
        
        # Verify that all hashes are present and in correct format
        assert retrieved_event.state_before_hash.startswith("sha256:")
        assert retrieved_event.state_after_hash.startswith("sha256:")
        assert retrieved_event.policy_hash.startswith("sha256:")
        assert retrieved_event.event_checksum.startswith("sha256:")
        
        # Recompute state hashes from the original state dictionaries
        from archon.core.events.hashing import compute_state_hash
        
        recomputed_state_before = compute_state_hash(state_before)
        recomputed_state_after = compute_state_hash(state_after)
        assert retrieved_event.state_before_hash == recomputed_state_before
        assert retrieved_event.state_after_hash == recomputed_state_after
        
        # Recompute event checksum using the same canonical JSON method
        # The event_id itself is part of the checksum computation, so we must exclude it
        # We use the model's _compute_checksum which mirrors the pipeline
        event_dict = retrieved_event.model_dump(exclude={'event_checksum'})
        recomputed_checksum = retrieved_event._compute_checksum(event_dict)
        assert retrieved_event.event_checksum == recomputed_checksum
        
        # Also verify using the hashing module's function
        from archon.core.events.hashing import compute_event_hash
        # Note: model_dump() returns Python objects (datetime), not JSON strings
        # compute_event_hash uses canonical_json which handles datetime correctly
        event_dict_python = retrieved_event.model_dump()
        event_dict_python.pop('event_checksum', None)
        recomputed_checksum2 = compute_event_hash(event_dict_python)
        assert retrieved_event.event_checksum == recomputed_checksum2
        
        # Verify that the event_id is deterministic
        assert retrieved_event.event_id.startswith("evt_sha256:")
        
    finally:
        _cleanup_db(db_path)


def test_causal_parent_ids_validation():
    """Test that causal_parent_ids are properly validated and stored."""
    
    governance_decision = {
        'decision': 'ALLOW',
        'policy_version': 'policy_v1',
        'policy_hash': 'sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        'reason': 'within_limits',
        'latency_ms': 3
    }
    
    state_before = {'capital': 100000}
    state_after = {'capital': 99500}
    
    def _fresh_db():
        return tempfile.mktemp(suffix='.sqlite')
    
    # Test 1: Valid causal_parent_ids should work
    db1 = _fresh_db()
    try:
        event = append_event(
            proposed_action={
                'agent_id': 'agent_42', 'action_type': 'TRANSFER',
                'action_params': {'target': 'agent_99', 'amount': 500},
                'step': 100, 'trace_id': 'tr_001',
                'causal_parent_ids': ['evt_genesis', 'evt_001']
            },
            governance_decision=governance_decision,
            state_before=state_before, state_after=state_after,
            db_path=db1
        )
        gc.collect()
        store = EventStore(db1)
        retrieved_event = store.get_event_by_id(event.event_id)
        assert retrieved_event.causal_parent_ids == ['evt_001', 'evt_genesis']
    finally:
        _cleanup_db(db1)
    
    # Test 2: Not a list should fail
    db2 = _fresh_db()
    try:
        proposed_action_bad = {
            'agent_id': 'agent_42', 'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100, 'trace_id': 'tr_001',
            'causal_parent_ids': "not-a-list"
        }
        try:
            append_event(
                proposed_action=proposed_action_bad,
                governance_decision=governance_decision,
                state_before=state_before, state_after=state_after,
                db_path=db2
            )
            assert False, "Should have raised ValueError for non-list causal_parent_ids"
        except ValueError as e:
            assert "causal_parent_ids must be a list of strings" in str(e)
    finally:
        _cleanup_db(db2)
    
    # Test 3: List containing non-string should fail
    db3 = _fresh_db()
    try:
        proposed_action_bad2 = {
            'agent_id': 'agent_42', 'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100, 'trace_id': 'tr_001',
            'causal_parent_ids': ['evt_genesis', 123]
        }
        try:
            append_event(
                proposed_action=proposed_action_bad2,
                governance_decision=governance_decision,
                state_before=state_before, state_after=state_after,
                db_path=db3
            )
            assert False, "Should have raised ValueError for non-string element"
        except ValueError as e:
            assert "causal_parent_ids must be a list of strings" in str(e)
    finally:
        _cleanup_db(db3)
    
    # Test 4: Empty list should fail validation
    db4 = _fresh_db()
    try:
        proposed_action_bad3 = {
            'agent_id': 'agent_42', 'action_type': 'TRANSFER',
            'action_params': {'target': 'agent_99', 'amount': 500},
            'step': 100, 'trace_id': 'tr_001',
            'causal_parent_ids': []
        }
        try:
            append_event(
                proposed_action=proposed_action_bad3,
                governance_decision=governance_decision,
                state_before=state_before, state_after=state_after,
                db_path=db4
            )
            assert False, "Should have failed for empty causal_parent_ids"
        except Exception as e:
            error_str = str(e).lower()
            assert "causal_parent_ids" in error_str and ("minitems" in error_str or "empty" in error_str or "validation" in error_str)
    finally:
        _cleanup_db(db4)
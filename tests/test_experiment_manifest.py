"""
Tests for Experiment Manifest (I10).
"""
import gc, os, tempfile

from archon.core.events.store import EventStore, append_event
from archon.core.events.models import GenesisEvent
from archon.core.events.hashing import compute_state_hash
from archon.core.replay import verify_experiment


VALID_HASH = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _cleanup(db):
    gc.collect()
    try:
        os.unlink(db)
    except PermissionError:
        pass


def test_create_experiment_manifest():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment(
            experiment_id="exp_001",
            seed=42,
            runtime_version="0.1.0",
            schema_version="1.0",
            policy_version="policy_v1",
            policy_hash=VALID_HASH,
        )
        exp = store.get_experiment("exp_001")
        assert exp is not None
        assert exp["seed"] == 42
        assert exp["runtime_version"] == "0.1.0"
        assert exp["schema_version"] == "1.0"
        assert exp["policy_version"] == "policy_v1"
        assert exp["policy_hash"] == VALID_HASH
        assert exp["event_count"] == 0
    finally:
        _cleanup(db)


def test_create_experiment_idempotent():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment("exp_001", 1, "0.1.0", "1.0", "v1", VALID_HASH)
        store.create_experiment("exp_001", 1, "0.1.0", "1.0", "v1", VALID_HASH)
        assert store.get_experiment("exp_001") is not None
    finally:
        _cleanup(db)


def test_event_count_increments():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment("exp_001", 42, "0.1.0", "1.0", "v1", VALID_HASH)

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        store.append_event(GenesisEvent(
            state_before_hash=compute_state_hash({}),
            state_after_hash=compute_state_hash(state),
        ))

        append_event(
            proposed_action={
                "agent_id": "a", "action_type": "MINT",
                "action_params": {"amount": 100},
                "step": 1, "trace_id": "tr_1",
                "causal_parent_ids": ["genesis"],
            },
            governance_decision={
                "decision": "ALLOW", "policy_version": "v1",
                "policy_hash": VALID_HASH, "reason": "test",
            },
            state_before=state,
            state_after={"step": 1, "agents": {"a": {"balance": 100, "status": "ACTIVE"}},
                         "system": {"event_count": 1}},
            db_path=db,
            experiment_id="exp_001",
        )

        exp = store.get_experiment("exp_001")
        assert exp["event_count"] == 1
    finally:
        _cleanup(db)


def test_events_linked_to_experiment():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment("exp_001", 42, "0.1.0", "1.0", "v1", VALID_HASH)

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        store.append_event(GenesisEvent(
            state_before_hash=compute_state_hash({}),
            state_after_hash=compute_state_hash(state),
        ))

        ev = append_event(
            proposed_action={
                "agent_id": "a", "action_type": "MINT",
                "action_params": {"amount": 100},
                "step": 1, "trace_id": "tr_1",
                "causal_parent_ids": ["genesis"],
            },
            governance_decision={
                "decision": "ALLOW", "policy_version": "v1",
                "policy_hash": VALID_HASH, "reason": "test",
            },
            state_before=state,
            state_after={"step": 1, "agents": {"a": {"balance": 100, "status": "ACTIVE"}},
                         "system": {"event_count": 1}},
            db_path=db,
            experiment_id="exp_001",
        )

        retrieved = store.get_event_by_id(ev.event_id)
        assert retrieved.experiment_id == "exp_001"
    finally:
        _cleanup(db)


def test_verify_experiment_passes():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment("exp_001", 42, "0.1.0", "1.0", "v1", VALID_HASH)

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        store.append_event(GenesisEvent(
            state_before_hash=compute_state_hash({}),
            state_after_hash=compute_state_hash(state),
        ))

        ev = append_event(
            proposed_action={
                "agent_id": "a", "action_type": "MINT",
                "action_params": {"amount": 100},
                "step": 1, "trace_id": "tr_1",
                "causal_parent_ids": ["genesis"],
            },
            governance_decision={
                "decision": "ALLOW", "policy_version": "v1",
                "policy_hash": VALID_HASH, "reason": "test",
            },
            state_before=state,
            state_after={"step": 1, "agents": {"a": {"balance": 100, "status": "ACTIVE"}},
                         "system": {"event_count": 1}},
            db_path=db,
            experiment_id="exp_001",
        )

        exp = store.get_experiment("exp_001")
        events = store.get_events_range(1, 100)
        violations = verify_experiment(exp, events)
        assert violations == []
    finally:
        _cleanup(db)


def test_verify_experiment_mismatch():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.create_experiment("exp_001", 42, "0.1.0", "1.0", "v1", VALID_HASH)

        ev = append_event(
            proposed_action={
                "agent_id": "a", "action_type": "MINT",
                "action_params": {"amount": 100},
                "step": 1, "trace_id": "tr_1",
                "causal_parent_ids": ["genesis"],
            },
            governance_decision={
                "decision": "ALLOW", "policy_version": "v1",
                "policy_hash": VALID_HASH, "reason": "test",
            },
            state_before={"step": 0, "agents": {}, "system": {"event_count": 0}},
            state_after={"step": 1, "agents": {"a": {"balance": 100, "status": "ACTIVE"}},
                         "system": {"event_count": 1}},
            db_path=db,
            experiment_id="exp_001",
        )

        exp = store.get_experiment("exp_001")
        events = store.get_events_range(1, 100)
        violations = verify_experiment(exp, events)
        assert violations == []

        import copy
        corrupted = copy.deepcopy(ev)
        object.__setattr__(corrupted, 'experiment_id', 'exp_WRONG')
        violations2 = verify_experiment(exp, [corrupted])
        assert len(violations2) > 0
    finally:
        _cleanup(db)


def test_experiment_via_cli():
    from archon.cli import cmd_run, build_parser
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(["run", "--steps", "3", "--seed", "7",
                                   "--db", db, "--no-verify", "--agents", "alice"])
        cmd_run(args)
        gc.collect()

        store = EventStore(db)
        experiments = store.get_all_experiments()
        assert len(experiments) == 1
        exp = experiments[0]
        assert exp["seed"] == 7
        assert exp["event_count"] == 3
        assert exp["runtime_version"] == "0.1.0"
        assert exp["schema_version"] == "1.0"
        assert exp["policy_version"] == "default_v1"

        events = store.get_events_range(1, 100)
        violations = verify_experiment(exp, events)
        assert violations == [], f"Unexpected violations: {violations}"
    finally:
        _cleanup(db)

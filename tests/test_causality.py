"""Tests for Causal Graph — DAG validation, cycle detection, ancestor traversal."""

import gc
import json
import tempfile
from datetime import datetime, timezone

import pytest

from archon.core.causality import CausalGraph, ParentNotFoundError, CausalCycleError, CausalMonotonicityError
from archon.core.events.store import EventStore
from archon.core.events.models import SystemicEvent, GenesisEvent


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def db_path():
    path = tempfile.mktemp(suffix=".sqlite")
    yield path
    gc.collect()


def _make_event(store, event_id, causal_parent_ids, step, agent_id="alice",
                action_type="MINT", action_params=None, governance_decision="ALLOW",
                policy_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"):
    """Helper: create and store a minimal event."""
    state_hash = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    event = SystemicEvent(
        event_id=event_id,
        event_version="1.0",
        timestamp=datetime.fromtimestamp(step, tz=timezone.utc),
        step=step,
        trace_id=f"tr_{step}",
        causal_parent_ids=causal_parent_ids,
        agent_id=agent_id,
        action_type=action_type,
        action_params=action_params or {},
        governance_decision=governance_decision,
        policy_version="test_v1",
        policy_hash=policy_hash,
        reason="test",
        latency_ms=0,
        risk_snapshot_ref=None,
        state_before_hash=state_hash,
        state_after_hash=state_hash,
    )
    store.append_event(event)
    return event


# ============================================================
# CausalGraph.build
# ============================================================

class TestBuild:
    def test_empty_store(self, db_path):
        store = EventStore(db_path)
        graph = CausalGraph.build(store)
        assert len(graph._parent_map) == 0
        assert len(graph._children_map) == 0

    def test_single_genesis(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        graph = CausalGraph.build(store)
        assert graph.exists("genesis")
        assert graph._parent_map["genesis"] == {"_ROOT_"}

    def test_event_chain(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        _make_event(store, "evt_2", ["evt_1"], 2)
        _make_event(store, "evt_3", ["evt_2"], 3)

        graph = CausalGraph.build(store)
        assert graph.exists("evt_1")
        assert graph.exists("evt_2")
        assert graph.exists("evt_3")
        assert graph._parent_map["evt_1"] == {"genesis"}
        assert graph._parent_map["evt_2"] == {"evt_1"}
        assert graph._parent_map["evt_3"] == {"evt_2"}

    def test_multiple_parents(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        _make_event(store, "evt_b", ["genesis"], 1)
        _make_event(store, "evt_c", ["evt_a", "evt_b"], 2)

        graph = CausalGraph.build(store)
        assert graph._parent_map["evt_c"] == {"evt_a", "evt_b"}


# ============================================================
# validate_parents_exist
# ============================================================

class TestValidateParentsExist:
    def test_existing_parent(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        graph = CausalGraph.build(store)
        graph._validate_parents_exist("evt_2", ["evt_1"], store)

    def test_root_parent_always_valid(self, db_path):
        store = EventStore(db_path)
        graph = CausalGraph.build(store)
        graph._validate_parents_exist("evt_1", ["_ROOT_"], store)

    def test_missing_parent(self, db_path):
        store = EventStore(db_path)
        graph = CausalGraph.build(store)
        with pytest.raises(ParentNotFoundError, match="not found"):
            graph._validate_parents_exist("evt_x", ["nonexistent"], store)


# ============================================================
# validate_acyclic
# ============================================================

class TestValidateAcyclic:
    def test_simple_chain_is_acyclic(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        _make_event(store, "evt_2", ["evt_1"], 2)
        graph = CausalGraph.build(store)
        graph._validate_acyclic("evt_3", ["evt_2"])  # should not raise

    def test_diamond_is_acyclic(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        _make_event(store, "evt_b", ["genesis"], 1)
        _make_event(store, "evt_c", ["evt_a", "evt_b"], 2)
        graph = CausalGraph.build(store)
        graph._validate_acyclic("evt_d", ["evt_c"])

    def test_self_loop_detected(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        graph = CausalGraph.build(store)
        with pytest.raises(CausalCycleError):
            graph._validate_acyclic("genesis", ["genesis"])

    def test_back_edge_detected(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        _make_event(store, "evt_b", ["evt_a"], 2)
        graph = CausalGraph.build(store)
        with pytest.raises(CausalCycleError):
            graph._validate_acyclic("evt_a", ["evt_b"])


# ============================================================
# validate_causal_monotonicity
# ============================================================

class TestCausalMonotonicity:
    def test_step_gte_parent(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        graph = CausalGraph.build(store)
        graph._validate_causal_monotonicity("evt_2", ["evt_1"], 2, store)

    def test_step_equal_to_parent(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        graph = CausalGraph.build(store)
        graph._validate_causal_monotonicity("evt_2", ["evt_1"], 1, store)

    def test_step_less_than_parent(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 5)
        graph = CausalGraph.build(store)
        with pytest.raises(CausalMonotonicityError, match="step 3 which is less than parent"):
            graph._validate_causal_monotonicity("evt_2", ["evt_1"], 3, store)

    def test_root_parent_skipped(self, db_path):
        store = EventStore(db_path)
        graph = CausalGraph.build(store)
        graph._validate_causal_monotonicity("evt_1", ["_ROOT_"], 1, store)


# ============================================================
# ancestors
# ============================================================

class TestAncestors:
    def test_single_ancestor(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        _make_event(store, "evt_2", ["evt_1"], 2)
        graph = CausalGraph.build(store)
        ancestors = graph.ancestors("evt_2")
        assert "genesis" in ancestors
        assert "evt_1" in ancestors
        assert "evt_2" not in ancestors

    def test_diamond_ancestors(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        _make_event(store, "evt_b", ["genesis"], 1)
        _make_event(store, "evt_c", ["evt_a", "evt_b"], 2)
        graph = CausalGraph.build(store)
        ancestors = graph.ancestors("evt_c")
        assert ancestors == {"genesis", "evt_a", "evt_b"}

    def test_genesis_has_root(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        graph = CausalGraph.build(store)
        ancestors = graph.ancestors("genesis")
        assert ancestors == set()


# ============================================================
# causal_chain
# ============================================================

class TestCausalChain:
    def test_ordered_chain(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        _make_event(store, "evt_2", ["evt_1"], 2)
        _make_event(store, "evt_3", ["evt_2"], 3)
        graph = CausalGraph.build(store)
        chain = graph.causal_chain("evt_3")
        assert chain == ["genesis", "evt_1", "evt_2", "evt_3"]

    def test_chain_ends_with_event(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        graph = CausalGraph.build(store)
        chain = graph.causal_chain("evt_a")
        assert chain[-1] == "evt_a"


# ============================================================
# full validate pipeline
# ============================================================

class TestValidate:
    def test_valid_chain_passes(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 1)
        graph = CausalGraph.build(store)
        graph.validate("evt_2", ["evt_1"], 2, store)

    def test_missing_parent_raises(self, db_path):
        store = EventStore(db_path)
        graph = CausalGraph.build(store)
        with pytest.raises(ParentNotFoundError):
            graph.validate("evt_x", ["missing"], 1, store)

    def test_cycle_raises(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_a", ["genesis"], 1)
        graph = CausalGraph.build(store)
        with pytest.raises(CausalCycleError):
            graph.validate("genesis", ["evt_a"], 2, store)

    def test_bad_monotonicity_raises(self, db_path):
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        _make_event(store, "evt_1", ["genesis"], 10)
        graph = CausalGraph.build(store)
        with pytest.raises(CausalMonotonicityError):
            graph.validate("evt_2", ["evt_1"], 5, store)


# ============================================================
# Placeholder replacements (store.py)
# ============================================================

class TestStorePlaceholders:
    def test_validate_parent_exists_root(self, db_path):
        from archon.core.events.store import validate_parent_exists
        store = EventStore(db_path)
        assert validate_parent_exists("_ROOT_", store) is True

    def test_validate_parent_exists_existing(self, db_path):
        from archon.core.events.store import validate_parent_exists
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        assert validate_parent_exists("genesis", store) is True

    def test_validate_parent_exists_missing(self, db_path):
        from archon.core.events.store import validate_parent_exists
        store = EventStore(db_path)
        assert validate_parent_exists("nonexistent", store) is False

    def test_validate_acyclic_valid(self, db_path):
        from archon.core.events.store import validate_acyclic
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        assert validate_acyclic("evt_1", ["genesis"], store) is True

    def test_validate_acyclic_cycle(self, db_path):
        from archon.core.events.store import validate_acyclic
        store = EventStore(db_path)
        store.append_event(GenesisEvent())
        assert validate_acyclic("genesis", ["genesis"], store) is False

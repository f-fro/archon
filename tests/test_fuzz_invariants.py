"""
Property-based fuzz tests for Archon invariants.
Uses Hypothesis to verify determinism, causal acyclicity, and replay integrity
under random simulation parameters.
"""

import gc
import os
import tempfile
from typing import List, Set

from hypothesis import given, settings, strategies as st

from archon.cli import build_parser, cmd_run, cmd_replay, cmd_audit
from archon.core.events.store import EventStore
from archon.core.replay import ReplayEngine, verify_integrity
from archon.core.causality import CausalGraph


def _cleanup(db):
    gc.collect()
    try:
        if os.path.exists(db):
            os.unlink(db)
    except PermissionError:
        pass


def _run_args(params: dict, db: str) -> List[str]:
    """Build argparse args list for a simulation run."""
    return (
        ["run", "--steps", str(params["steps"]), "--seed", str(params["seed"]),
         "--db", db, "--no-verify", "--agents"]
        + params["agents"]
    )


# ============================================================
# Strategy: simulation parameters
# ============================================================

sim_params = st.fixed_dictionaries({
    "seed": st.integers(min_value=0, max_value=2**16 - 1),
    "steps": st.integers(min_value=1, max_value=20),
    "agents": st.lists(
        st.text(min_size=2, max_size=8, alphabet="abcdefgh"),
        min_size=1, max_size=5, unique=True,
    ),
})


# ============================================================
# Invariant 1: Determinism — same params -> identical DB
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_deterministic_simulation(params):
    """Same seed, steps, agents -> identical event sequence."""
    db1 = tempfile.mktemp(suffix=".sqlite")
    db2 = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()

        args1 = parser.parse_args(_run_args(params, db1))
        cmd_run(args1)

        args2 = parser.parse_args(_run_args(params, db2))
        cmd_run(args2)

        store1 = EventStore(db1)
        store2 = EventStore(db2)

        assert store1.get_event_count() == store2.get_event_count(), \
            "Event count must match between identical runs"

        events1 = store1.get_events_range(0, 2**31 - 1)
        events2 = store2.get_events_range(0, 2**31 - 1)

        for i, (e1, e2) in enumerate(zip(events1, events2)):
            assert e1.event_id == e2.event_id, \
                f"Event {i} differs: {e1.event_id} vs {e2.event_id}"
            assert e1.event_checksum == e2.event_checksum, \
                f"Checksum mismatch at event {i}"
    finally:
        _cleanup(db1)
        _cleanup(db2)


# ============================================================
# Invariant 2: Causal graph is always a DAG (no cycles)
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_causal_graph_is_acyclic(params):
    """Every simulation produces a valid DAG."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(_run_args(params, db))
        cmd_run(args)

        store = EventStore(db)
        graph = CausalGraph.build(store)

        for eid in graph._parent_map:
            parents = graph._parent_map[eid]
            assert eid not in parents, f"Self-loop detected for {eid}"

        for eid in graph._parent_map:
            ancestors = graph.ancestors(eid)
            assert eid not in ancestors, f"Cycle detected for {eid}"

        for eid in graph._parent_map:
            for parent in graph._parent_map[eid]:
                if parent == "_ROOT_":
                    continue
                parent_step = graph._step_map.get(parent, 0)
                child_step = graph._step_map.get(eid, 0)
                assert child_step >= parent_step, \
                    f"Child {eid} (step {child_step}) precedes parent {parent} (step {parent_step})"
    finally:
        _cleanup(db)


# ============================================================
# Invariant 3: Replay integrity always passes
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_replay_integrity_always_passes(params):
    """Replay verification after any simulation."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(_run_args(params, db))
        cmd_run(args)

        gc.collect()
        store = EventStore(db)
        events = store.get_events_range(1, 2**31 - 1)
        report = verify_integrity(events)
        assert report.passed, (
            f"Replay integrity failed: {len(report.failures)} failures out of {report.total_events}"
        )
        assert report.verified_events == report.total_events
    finally:
        _cleanup(db)


# ============================================================
# Invariant 4: Hash chain — each event's state_before_hash
#              matches previous event's state_after_hash
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_hash_chain_integrity(params):
    """state_before_hash of event N+1 == state_after_hash of event N."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(_run_args(params, db))
        cmd_run(args)

        gc.collect()
        store = EventStore(db)
        events = store.get_events_range(0, 2**31 - 1)

        prev_hash = None
        for event in events:
            if event.action_type == "GENESIS":
                prev_hash = event.state_after_hash
                continue
            if prev_hash is not None:
                assert event.state_before_hash == prev_hash, (
                    f"Hash chain broken at event {event.event_id} (step {event.step}): "
                    f"state_before_hash {event.state_before_hash} "
                    f"!= previous state_after_hash {prev_hash}"
                )
            prev_hash = event.state_after_hash
    finally:
        _cleanup(db)


# ============================================================
# Invariant 5: Causal parent IDs reference existing events
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_all_causal_parents_exist(params):
    """Every causal_parent_id references an existing event or _ROOT_."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(_run_args(params, db))
        cmd_run(args)

        gc.collect()
        store = EventStore(db)
        all_ids: Set[str] = set()
        for e in store.get_events_range(0, 2**31 - 1):
            all_ids.add(e.event_id)

        for e in store.get_events_range(0, 2**31 - 1):
            for pid in e.causal_parent_ids:
                if pid == "_ROOT_":
                    continue
                assert pid in all_ids, (
                    f"Event {e.event_id} references missing parent {pid}"
                )
    finally:
        _cleanup(db)


# ============================================================
# Invariant 6: Causal monotonicity — parent step <= child step
# ============================================================

@settings(max_examples=30, deadline=None)
@given(params=sim_params)
def test_causal_monotonicity_holds(params):
    """For every causal edge, parent step <= child step."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(_run_args(params, db))
        cmd_run(args)

        gc.collect()
        store = EventStore(db)
        events = {e.event_id: e for e in store.get_events_range(0, 2**31 - 1)}

        for eid, event in events.items():
            for pid in event.causal_parent_ids:
                if pid not in events:
                    continue
                parent = events[pid]
                assert event.step >= parent.step, (
                    f"Monotonicity violated: event {eid} (step {event.step}) "
                    f"has parent {pid} (step {parent.step})"
                )
    finally:
        _cleanup(db)


# ============================================================
# Invariant 7: CLI replay command succeeds after run
# ============================================================

@settings(max_examples=15, deadline=None)
@given(params=sim_params)
def test_cli_replay_after_run(params):
    """archon replay exits 0 after archon run."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        run_args = parser.parse_args(_run_args(params, db))
        cmd_run(run_args)

        gc.collect()
        replay_args = parser.parse_args(["replay", "--db", db])
        rc = cmd_replay(replay_args)
        assert rc == 0
    finally:
        _cleanup(db)


# ============================================================
# Invariant 8: Causal graph topology is deterministic
# ============================================================

@settings(max_examples=15, deadline=None)
@given(params=sim_params)
def test_causal_graph_topology_deterministic(params):
    """Causal graph structure is identical across runs with same seed."""
    db1 = tempfile.mktemp(suffix=".sqlite")
    db2 = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()

        for db in [db1, db2]:
            args = parser.parse_args(_run_args(params, db))
            cmd_run(args)

        graph1 = CausalGraph.build(EventStore(db1))
        graph2 = CausalGraph.build(EventStore(db2))

        assert set(graph1._parent_map.keys()) == set(graph2._parent_map.keys())

        for eid in graph1._parent_map:
            assert graph1._parent_map[eid] == graph2._parent_map[eid], \
                f"Edge set differs for {eid}"

        for eid in graph1._parent_map:
            assert graph1.ancestors(eid) == graph2.ancestors(eid), \
                f"Ancestor set differs for {eid}"
    finally:
        _cleanup(db1)
        _cleanup(db2)

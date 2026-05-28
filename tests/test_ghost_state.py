"""
Tests for Ghost State (counterfactual fork replay), Economic Accounting,
and OverrideLLMProvider — the "strongest combo" from the ARCHON roadmap.
"""

import gc
import json
import os
import tempfile

import pytest

from archon.core.events.models import GenesisEvent
from archon.core.events.store import EventStore
from archon.core.events.runtime import submit_action
from archon.core.governance import DecisionType, PolicyRule, PolicySet
from archon.core.replay import ReplayEngine
from archon.llm import MockLLMProvider, OverrideLLMProvider, ToolCall, LlmAgentLoop


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def db():
    path = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(path)
        store.append_event(GenesisEvent())
        yield path
    finally:
        gc.collect()
        try:
            os.unlink(path)
        except PermissionError:
            pass


@pytest.fixture
def allow_policy():
    return PolicySet(
        policy_version="test_v1",
        rules=(
            PolicyRule(
                rule_id="allow_all", priority=10,
                condition={}, decision=DecisionType.ALLOW,
            ),
        ),
    )


def _run_simulation(db: str, policy: PolicySet, steps: int = 5,
                    seed: int = 42) -> tuple[ReplayEngine, dict]:
    """Run a deterministic simulation, return (engine, final_state)."""
    from archon.determinism import DeterministicRandom
    from archon.core.replay.state_reducer import reduce_state

    store = EventStore(db)
    rng = DeterministicRandom(seed)
    agent_ids = ["alice", "bob"]
    state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
    last_global = "genesis"
    last_per_agent = {}

    for step in range(1, steps + 1):
        agent = rng.choice(agent_ids)
        agent_balance = state.get("agents", {}).get(agent, {}).get("balance", 0.0)
        existing = [a for a in agent_ids if a in state.get("agents", {})]

        if agent_balance < 50 or not existing:
            atype, aparams = "MINT", {"amount": 100.0}
        elif len(existing) >= 2 and rng.choice([True, False]):
            targets = [a for a in existing if a != agent]
            atype, aparams = "TRANSFER", {"target": rng.choice(targets), "amount": 30.0}
        else:
            atype, aparams = "MINT", {"amount": 50.0}

        parents = {last_global}
        if agent in last_per_agent and last_per_agent[agent] != last_global:
            parents.add(last_per_agent[agent])

        ev = submit_action(
            state=state, agent_id=agent, action_type=atype,
            action_params=aparams, step=step, trace_id=f"tr_{step}",
            causal_parent_ids=sorted(parents), policy=policy,
            cost={"compute": 1.0, "exposure": float(aparams.get("amount", 0))},
            db_path=db,
        )
        last_global = ev.event_id
        last_per_agent[agent] = ev.event_id
        state = reduce_state(state, ev)

    return ReplayEngine(EventStore(db)), state


# ============================================================
# Test 1: snapshot_at returns state + remaining events
# ============================================================
def test_snapshot_at(db, allow_policy):
    engine, final = _run_simulation(db, allow_policy, steps=10)
    state, remaining = engine.snapshot_at(5)

    assert state["step"] == 5
    assert len(remaining) > 0
    assert all(e.step > 5 for e in remaining)


# ============================================================
# Test 2: fork_replay produces different state with changed event
# ============================================================
def test_fork_replay_changes_state(db, allow_policy):
    engine, final = _run_simulation(db, allow_policy, steps=10)
    state, remaining = engine.snapshot_at(5)

    # Alter the first remaining event: make it MINT 999999
    from copy import deepcopy
    alt = deepcopy(remaining)
    import sys
    # SystemicEvent is frozen — use object.__setattr__
    object.__setattr__(alt[0], "action_type", "MINT")
    object.__setattr__(alt[0], "action_params", {"amount": 999999.0})

    # Replay both paths
    orig_result = engine.fork_replay(state, remaining)
    fork_result = engine.fork_replay(state, alt)

    # The forked path should have a wildly different balance
    fork_balance = sum(
        a.get("balance", 0) for a in fork_result.get("agents", {}).values()
    )
    orig_balance = sum(
        a.get("balance", 0) for a in orig_result.get("agents", {}).values()
    )
    assert fork_balance != orig_balance, "Fork should change state"


# ============================================================
# Test 3: fork_replay is pure — doesn't write to DB
# ============================================================
def test_fork_replay_is_pure(db, allow_policy):
    engine, final = _run_simulation(db, allow_policy, steps=5)
    state, remaining = engine.snapshot_at(3)

    from copy import deepcopy
    alt = deepcopy(remaining)
    object.__setattr__(alt[0], "action_params", {"amount": 777.0})

    fork_result = engine.fork_replay(state, alt)

    # DB should still have the same event count
    count_before = EventStore(db).get_event_count()
    _ = engine.fork_replay(state, alt)  # run again
    count_after = EventStore(db).get_event_count()
    assert count_before == count_after


# ============================================================
# Test 4: economic_trajectory aggregates cost across steps
# ============================================================
def test_economic_trajectory(db, allow_policy):
    engine, final = _run_simulation(db, allow_policy, steps=10)
    costs = engine.economic_trajectory(from_step=1)

    assert "compute" in costs
    assert costs["compute"] >= 10.0  # at least 10 steps * 1.0
    assert costs["exposure"] >= 0


# ============================================================
# Test 5: economic_trajectory with range filtering
# ============================================================
def test_economic_trajectory_range(db, allow_policy):
    engine, final = _run_simulation(db, allow_policy, steps=10)
    first_half = engine.economic_trajectory(from_step=1, to_step=5)
    second_half = engine.economic_trajectory(from_step=6, to_step=10)

    assert first_half["compute"] >= 0
    assert second_half["compute"] >= 0


# ============================================================
# Test 6: OverrideLLMProvider overrides at specific call
# ============================================================
def test_override_llm_provider():
    delegate = MockLLMProvider()
    override_tc = ToolCall("submit_action", {
        "action_type": "FREEZE_AGENT",
        "action_params": {},
        "reasoning": "override test",
    })
    provider = OverrideLLMProvider(
        delegate=delegate,
        override_at_call=2,
        override_tool_call=override_tc,
    )

    tools = []

    # Call 1 — normal
    tc1 = provider.generate_structured("sys", "act", tools, seed=0)
    assert tc1.arguments["action_type"] == "MINT"

    # Call 2 — overridden
    tc2 = provider.generate_structured("sys", "act", tools, seed=0)
    assert tc2.arguments["action_type"] == "FREEZE_AGENT"
    assert tc2.arguments["reasoning"] == "override test"

    # Call 3 — back to normal
    tc3 = provider.generate_structured("sys", "act", tools, seed=0)
    assert tc3.arguments["action_type"] == "MINT"


# ============================================================
# Test 7: OverrideLLMProvider in LlmAgentLoop
# ============================================================
def test_override_in_agent_loop(db):
    store = EventStore(db)

    policy = PolicySet(
        policy_version="test_v1",
        rules=(
            PolicyRule(
                rule_id="allow_all", priority=10,
                condition={}, decision=DecisionType.ALLOW,
            ),
        ),
    )

    delegate = MockLLMProvider()

    # Override the 2nd LLM call with a massive MINT
    override_tc = ToolCall("submit_action", {
        "action_type": "MINT",
        "action_params": {"amount": 999999},
        "reasoning": "black swan override",
    })
    provider = OverrideLLMProvider(
        delegate=delegate,
        override_at_call=2,
        override_tool_call=override_tc,
    )

    loop = LlmAgentLoop(
        provider=provider,
        policy=policy,
        agent_ids=["alice"],
        seed=42,
    )

    from archon.core.replay.state_reducer import reduce_state
    state = {"step": 0, "agents": {}, "system": {"event_count": 0}}

    # Step 1 — normal
    ev1 = loop.run_step(state, step_num=1, db_path=db)
    state = reduce_state(state, ev1)
    assert ev1.action_type == "MINT"
    assert ev1.action_params.get("amount") == 100

    # Step 2 — overridden
    ev2 = loop.run_step(state, step_num=2, db_path=db)
    assert ev2.action_params.get("amount") == 999999
    state = reduce_state(state, ev2)

    # Step 3 — back to normal
    ev3 = loop.run_step(state, step_num=3, db_path=db)
    assert ev3.action_type == "MINT"


# ============================================================
# Test 8: Ghost State + OverrideLLMProvider end-to-end
#   Run sim → fork at step 2 → replay with override → compare cost
# ============================================================
def test_ghost_state_with_override_end_to_end(db, allow_policy):
    # Phase 1: Run normal simulation
    engine, final = _run_simulation(db, allow_policy, steps=5)

    # Phase 2: Fork at step 2 and override one event
    from copy import deepcopy
    state, remaining = engine.snapshot_at(2)

    orig_result = engine.fork_replay(state, remaining)
    orig_cost = engine.economic_trajectory(from_step=3)

    # Alter: turn the first event after fork into a huge MINT
    alt = deepcopy(remaining)
    object.__setattr__(alt[0], "action_type", "MINT")
    object.__setattr__(alt[0], "action_params", {"amount": 500000.0})
    # Also add cost so we see a difference
    object.__setattr__(alt[0], "cost",
                      {"compute": 1.0, "exposure": 500000.0})

    fork_result = engine.fork_replay(state, alt)

    # Verify the forked state has much more money
    orig_balance = sum(
        a.get("balance", 0) for a in orig_result.get("agents", {}).values()
    )
    fork_balance = sum(
        a.get("balance", 0) for a in fork_result.get("agents", {}).values()
    )
    assert fork_balance > orig_balance, (
        f"Fork with huge MINT should increase balance "
        f"({fork_balance} <= {orig_balance})"
    )


# ============================================================
# Test 9: CLI fork command parses correctly
# ============================================================
def test_cli_fork_parser():
    from archon.cli import build_parser
    parser = build_parser()
    args = parser.parse_args([
        "fork", "--db", "test.sqlite", "--at", "5",
        "--override-action", "MINT",
        "--override-params", '{"amount": 999}',
    ])
    assert args.command == "fork"
    assert args.at == 5
    assert args.override_action == "MINT"
    assert args.override_params == '{"amount": 999}'


# ============================================================
# Test 10: Cost field persists through store round-trip
# ============================================================
def test_cost_field_roundtrip(db, allow_policy):
    store = EventStore(db)

    ev = submit_action(
        state={"step": 0, "agents": {}, "system": {"event_count": 0}},
        agent_id="alice", action_type="MINT",
        action_params={"amount": 100.0},
        step=1, trace_id="tr_1", causal_parent_ids=["genesis"],
        policy=allow_policy,
        cost={"compute": 2.5, "exposure": 100.0, "latency_ms": 42.0},
        db_path=db,
    )

    assert ev.cost is not None
    assert ev.cost["compute"] == 2.5
    assert ev.cost["exposure"] == 100.0
    assert ev.cost["latency_ms"] == 42.0

    # Round-trip: read from store
    loaded = store.get_event_by_id(ev.event_id)
    assert loaded is not None
    assert loaded.cost == ev.cost

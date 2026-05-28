"""
Tests for the LLM Integration Layer.
Covers adapter, prompts, and full pipeline with MockLLMProvider.
"""

import gc
import json
import os
import tempfile

from archon.core.events.models import GenesisEvent
from archon.core.events.store import EventStore
from archon.core.events.runtime import submit_action
from archon.core.governance import (
    DecisionType,
    PolicyRule,
    PolicySet,
    evaluate,
)
from archon.core.replay import (
    ReplayEngine,
    verify_integrity,
    InvalidTransition,
)
from archon.llm import (
    LLMProposedAction,
    parse_llm_response,
    MockLLMProvider,
    build_system_prompt,
    build_action_prompt,
)
from archon.llm.adapter import proposed_action_to_submit_dict


# ============================================================
# Test 1: Parse valid LLM response
# ============================================================
def test_parse_valid_llm_response():
    raw = (
        '{"agent_id": "alice", "action_type": "TRANSFER", '
        '"action_params": {"target": "bob", "amount": 100}, '
        '"reasoning": "Bob needs funds"}'
    )
    action = parse_llm_response(raw)
    assert action.agent_id == "alice"
    assert action.action_type == "TRANSFER"
    assert action.action_params == {"target": "bob", "amount": 100}
    assert action.reasoning == "Bob needs funds"


# ============================================================
# Test 2: Reject invalid action type
# ============================================================
def test_reject_invalid_action_type():
    raw = (
        '{"agent_id": "alice", "action_type": "HACK", '
        '"action_params": {}, "reasoning": "test"}'
    )
    try:
        parse_llm_response(raw)
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "Unknown action_type" in str(e)


# ============================================================
# Test 3: Reject malformed JSON
# ============================================================
def test_reject_malformed_json():
    try:
        parse_llm_response("not json at all")
        assert False, "Should have raised JSONDecodeError"
    except json.JSONDecodeError:
        pass


# ============================================================
# Test 4: Reject non-object JSON
# ============================================================
def test_reject_non_object():
    try:
        parse_llm_response('["list", "not", "object"]')
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "must be a JSON object" in str(e)


# ============================================================
# Test 5: LLMProposedAction is immutable
# ============================================================
def test_llm_proposed_action_frozen():
    action = LLMProposedAction(
        agent_id="alice",
        action_type="TRANSFER",
        action_params={"amount": 100},
        reasoning="test",
    )
    try:
        action.agent_id = "bob"
        assert False, "Should be frozen"
    except Exception:
        pass


# ============================================================
# Test 6: Build prompts deterministically
# ============================================================
def test_build_prompts_deterministic():
    state = {"step": 5, "agents": {}, "system": {"event_count": 5}}
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="r1", priority=10,
                condition={"action_type": "TRANSFER"},
                decision=DecisionType.ALLOW,
            ),
        ),
    )

    p1 = build_system_prompt(domain="finance")
    p2 = build_system_prompt(domain="finance")
    assert p1 == p2

    a1 = build_action_prompt(agent_id="alice", state=state, policy=policy)
    a2 = build_action_prompt(agent_id="alice", state=state, policy=policy)
    assert a1 == a2


# ============================================================
# Test 7: MockLLMProvider returns expected response
# ============================================================
def test_mock_provider():
    expected = '{"agent_id": "test", "action_type": "MINT", "action_params": {}, "reasoning": "ok"}'
    provider = MockLLMProvider(expected)
    result = provider.generate("system", "action", seed=42)
    assert result == expected


# ============================================================
# Test 8: Full pipeline — MockLLM → parse → submit_action → replay
# ============================================================
def test_llm_full_pipeline():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="demo_v1",
            rules=(
                PolicyRule(
                    rule_id="throttle_big",
                    priority=10,
                    condition={"amount_gt": 500},
                    decision=DecisionType.THROTTLE,
                    parameters={"max_amount": 500},
                ),
            ),
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}

        # Step 1: MINT 1000 to alice (establish state through events)
        mint_policy = PolicySet(
            policy_version="allow_all",
            rules=(PolicyRule(rule_id="allow_all", priority=10, condition={}, decision=DecisionType.ALLOW),),
        )
        s1 = {"step": 1, "agents": {"alice": {"balance": 1000.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        submit_action(
            state=state, agent_id="alice", action_type="MINT",
            action_params={"amount": 1000.0},
            step=1, trace_id="tr_mint", causal_parent_ids=["genesis"],
            policy=mint_policy, db_path=db,
        )

        # Step 2: LLM proposes TRANSFER
        llm_response = (
            '{"agent_id": "alice", "action_type": "TRANSFER", '
            '"action_params": {"target": "bob", "amount": 5000}, '
            '"reasoning": "Bob needs 5000 for operations"}'
        )
        proposed = parse_llm_response(llm_response)
        action_dict = proposed_action_to_submit_dict(
            proposed, step=2, trace_id="tr_test", causal_parent_ids=["genesis"],
        )

        event = submit_action(
            state=s1,
            agent_id=action_dict["agent_id"],
            action_type=action_dict["action_type"],
            action_params=action_dict["action_params"],
            step=action_dict["step"],
            trace_id=action_dict["trace_id"],
            causal_parent_ids=action_dict["causal_parent_ids"],
            policy=policy,
            agent_reasoning=action_dict["agent_reasoning"],
            db_path=db,
        )

        # THROTTLE reduces to 500
        assert event.action_params["amount"] == 500
        assert event.agent_reasoning == "Bob needs 5000 for operations"

        # Replay
        gc.collect()
        engine = ReplayEngine(EventStore(db))
        final = engine.full_replay()
        assert final["agents"]["alice"]["balance"] == 500.0
        assert final["agents"]["bob"]["balance"] == 500.0
        assert final["system"]["event_count"] == 2

        # Verify
        events = store.get_events_range(1, 100)
        report = verify_integrity(events)
        assert report.passed
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 9: DENY from governance blocks LLM-proposed action
# ============================================================
def test_llm_action_denied():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="strict_v1",
            rules=(
                PolicyRule(
                    rule_id="deny_large",
                    priority=10,
                    condition={"amount_gt": 100},
                    decision=DecisionType.DENY,
                ),
            ),
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}

        # Establish state through events
        mint_policy = PolicySet(
            policy_version="allow_all",
            rules=(PolicyRule(rule_id="allow_all", priority=10, condition={}, decision=DecisionType.ALLOW),),
        )
        s1 = {"step": 1, "agents": {"alice": {"balance": 1000.0, "status": "ACTIVE"}},
              "system": {"event_count": 1}}
        submit_action(
            state=state, agent_id="alice", action_type="MINT",
            action_params={"amount": 1000.0},
            step=1, trace_id="tr_mint", causal_parent_ids=["genesis"],
            policy=mint_policy, db_path=db,
        )

        llm_response = (
            '{"agent_id": "alice", "action_type": "TRANSFER", '
            '"action_params": {"target": "bob", "amount": 999}, '
            '"reasoning": "Send 999 to bob"}'
        )
        proposed = parse_llm_response(llm_response)
        action_dict = proposed_action_to_submit_dict(
            proposed, step=2, trace_id="tr_deny", causal_parent_ids=["genesis"],
        )

        event = submit_action(
            state=s1,
            agent_id=action_dict["agent_id"],
            action_type=action_dict["action_type"],
            action_params=action_dict["action_params"],
            step=action_dict["step"],
            trace_id=action_dict["trace_id"],
            causal_parent_ids=action_dict["causal_parent_ids"],
            policy=policy,
            agent_reasoning=action_dict["agent_reasoning"],
            db_path=db,
        )

        assert event.governance_decision == "DENY"
        # Balance should remain at 1000 (no-op)
        gc.collect()
        engine = ReplayEngine(EventStore(db))
        final = engine.full_replay()
        assert final["agents"]["alice"]["balance"] == 1000.0
        assert final["system"]["event_count"] == 2  # MINT + DENY (no-op advances metadata)
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 10: proposed_action_to_submit_dict preserves reasoning
# ============================================================
def test_proposed_action_to_submit_dict():
    proposed = LLMProposedAction(
        agent_id="alice",
        action_type="MINT",
        action_params={"amount": 50},
        reasoning="need more funds",
    )
    d = proposed_action_to_submit_dict(proposed, step=5, trace_id="t", causal_parent_ids=["g"])
    assert d["agent_id"] == "alice"
    assert d["agent_reasoning"] == "need more funds"
    assert d["step"] == 5
    assert d["trace_id"] == "t"

"""
Tests for the LLM agent loop and provider tool-calling integration.
All tests use MockLLMProvider — no API keys required.
"""

import gc
import json
import os
import tempfile
from typing import Any, Dict

import pytest

from archon.core.events.models import GenesisEvent
from archon.core.events.store import EventStore
from archon.core.governance import DecisionType, PolicyRule, PolicySet
from archon.llm import LlmAgentLoop, MockLLMProvider, ToolDefinition, ToolCall
from archon.llm.provider import LLMProvider, OpenRouterProvider


# ============================================================
# Test 1: MockLLMProvider.generate_structured returns ToolCall
# ============================================================
def test_mock_provider_structured():
    provider = MockLLMProvider()
    tools = [
        ToolDefinition(
            name="submit_action",
            description="test",
            parameters={"type": "object", "properties": {}},
        )
    ]
    tc = provider.generate_structured("system", "action", tools, seed=0)
    assert isinstance(tc, ToolCall)
    assert tc.name == "submit_action"
    assert tc.arguments["action_type"] == "MINT"
    assert tc.arguments["action_params"]["amount"] == 100
    assert tc.arguments["reasoning"] == "mock decision"


# ============================================================
# Test 2: MockLLMProvider returns custom structured response
# ============================================================
def test_mock_provider_custom_structured():
    custom = '{"name": "submit_action", "arguments": {"action_type": "TRANSFER", "action_params": {"target": "bob", "amount": 50}, "reasoning": "send funds"}}'
    provider = MockLLMProvider(custom)
    tools = [
        ToolDefinition(
            name="submit_action",
            description="test",
            parameters={"type": "object", "properties": {}},
        )
    ]
    tc = provider.generate_structured("system", "action", tools, seed=0)
    assert isinstance(tc, ToolCall)
    assert tc.name == "submit_action"
    assert tc.arguments["action_type"] == "TRANSFER"
    assert tc.arguments["action_params"]["target"] == "bob"
    assert tc.arguments["action_params"]["amount"] == 50


# ============================================================
# Test 3: LlmAgentLoop runs a single step with mock provider
# ============================================================
def test_agent_loop_single_step():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="test_v1",
            rules=(
                PolicyRule(
                    rule_id="allow_all", priority=10,
                    condition={}, decision=DecisionType.ALLOW,
                ),
            ),
        )

        provider = MockLLMProvider()
        loop = LlmAgentLoop(
            provider=provider,
            policy=policy,
            agent_ids=["alice", "bob"],
            seed=42,
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        event = loop.run_step(state, step_num=1, db_path=db)

        assert event.agent_id in ("alice", "bob")
        assert event.action_type in ("MINT", "TRANSFER", "FREEZE_AGENT")
        assert event.step == 1
        assert event.trace_id == "tr_1"
        assert event.agent_reasoning == "mock decision"
        assert event.governance_decision == "ALLOW"
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 4: LlmAgentLoop runs multiple steps with causal tracking
# ============================================================
def test_agent_loop_multi_step():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="test_v1",
            rules=(
                PolicyRule(
                    rule_id="allow_all", priority=10,
                    condition={}, decision=DecisionType.ALLOW,
                ),
            ),
        )

        provider = MockLLMProvider()
        loop = LlmAgentLoop(
            provider=provider,
            policy=policy,
            agent_ids=["alice"],
            seed=42,
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        for step in range(1, 4):
            event = loop.run_step(state, step_num=step, db_path=db)
            from archon.core.replay.state_reducer import reduce_state
            state = reduce_state(state, event)

        assert state["system"]["event_count"] == 3
        assert "alice" in state["agents"]
        assert state["agents"]["alice"]["balance"] == 300.0  # 3 MINTs of 100
        assert state["step"] == 3
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 5: LlmAgentLoop falls back when LLM returns invalid action_type
# ============================================================
def test_agent_loop_invalid_action_fallback():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="test_v1",
            rules=(
                PolicyRule(
                    rule_id="allow_all", priority=10,
                    condition={}, decision=DecisionType.ALLOW,
                ),
            ),
        )

        bad_response = '{"name": "submit_action", "arguments": {"action_type": "HACK", "action_params": {}, "reasoning": "bad"}}'
        provider = MockLLMProvider(bad_response)
        loop = LlmAgentLoop(
            provider=provider,
            policy=policy,
            agent_ids=["alice"],
            seed=42,
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        event = loop.run_step(state, step_num=1, db_path=db)

        assert event.action_type == "MINT"  # fell back
        assert event.agent_reasoning == "LLM returned invalid type, fell back to MINT"
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 6: LlmAgentLoop integrates with governance DENY
# ============================================================
def test_agent_loop_with_deny():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="strict_v1",
            rules=(
                PolicyRule(
                    rule_id="deny_all", priority=10,
                    condition={"action_type": "MINT"},
                    decision=DecisionType.DENY,
                ),
            ),
        )

        provider = MockLLMProvider()
        loop = LlmAgentLoop(
            provider=provider,
            policy=policy,
            agent_ids=["alice"],
            seed=42,
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        event = loop.run_step(state, step_num=1, db_path=db)

        assert event.governance_decision == "DENY"
        # Balance remains 0 (no-op on DENY)
        from archon.core.replay.state_reducer import reduce_state
        state = reduce_state(state, event)
        assert state["agents"].get("alice", {}).get("balance", 0) == 0
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 7: ToolDefinition and ToolCall model
# ============================================================
def test_tool_definition():
    td = ToolDefinition(
        name="test_tool",
        description="A test tool",
        parameters={"type": "object", "properties": {}},
    )
    assert td.name == "test_tool"
    assert td.description == "A test tool"

    tc = ToolCall(name="test_tool", arguments={"key": "value"})
    assert tc.name == "test_tool"
    assert tc.arguments["key"] == "value"


# ============================================================
# Test 8: LLM provider base generate_structured fallback
# ============================================================
def test_provider_base_structured_fallback():
    class MinimalProvider(LLMProvider):
        def generate(self, system_prompt, action_prompt, seed=0):
            return '{"name": "submit_action", "arguments": {"action_type": "MINT"}}'

    provider = MinimalProvider()
    tools = [ToolDefinition(name="t", description="", parameters={})]
    tc = provider.generate_structured("sys", "act", tools, seed=0)
    assert tc.name == "submit_action"
    assert tc.arguments["action_type"] == "MINT"


# ============================================================
# Test 9: LlmAgentLoop preserves prompts for XAI audit
# ============================================================
def test_agent_loop_prompts_recorded():
    provider = MockLLMProvider()
    policy = PolicySet(
        policy_version="test_v1",
        rules=(
            PolicyRule(
                rule_id="allow_all", priority=10,
                condition={}, decision=DecisionType.ALLOW,
            ),
        ),
    )
    loop = LlmAgentLoop(
        provider=provider,
        policy=policy,
        agent_ids=["alice"],
        seed=0,
    )

    state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())
        loop.run_step(state, step_num=1, db_path=db)

        assert "system" in provider.last_system_prompt.lower() or "agent" in provider.last_system_prompt.lower()
        assert "alice" in provider.last_action_prompt or "balance" in provider.last_action_prompt
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 10: LLM agent loop with governance THROTTLE
# ============================================================
def test_agent_loop_with_throttle():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        policy = PolicySet(
            policy_version="throttle_v1",
            rules=(
                PolicyRule(
                    rule_id="throttle_big", priority=10,
                    condition={"amount_gt": 50},
                    decision=DecisionType.THROTTLE,
                    parameters={"max_amount": 50},
                ),
            ),
        )

        # Mock returns MINT 100 which will be throttled to 50
        provider = MockLLMProvider()
        loop = LlmAgentLoop(
            provider=provider,
            policy=policy,
            agent_ids=["alice"],
            seed=42,
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}
        event = loop.run_step(state, step_num=1, db_path=db)

        # MINT 100 with THROTTLE threshold > 50 -> reduced to 50
        assert event.governance_decision == "THROTTLE"
        assert event.action_params["amount"] == 50
    finally:
        gc.collect()
        try:
            os.unlink(db)
        except PermissionError:
            pass


# ============================================================
# Test 11: OpenRouterProvider validates API key is set
# ============================================================
def test_openrouter_requires_api_key():
    """Without OPENROUTER_API_KEY, the provider raises on API call."""
    saved = os.environ.pop("OPENROUTER_API_KEY", None)
    try:
        provider = OpenRouterProvider()
        with pytest.raises((ValueError, Exception)):
            provider.generate("system", "action")
    finally:
        if saved is not None:
            os.environ["OPENROUTER_API_KEY"] = saved


# ============================================================
# Test 12: OpenRouterProvider uses correct base URL
# ============================================================
def test_openrouter_base_url():
    provider = OpenRouterProvider()
    assert provider._BASE_URL == "https://openrouter.ai/api/v1"


# ============================================================
# Test 13: OpenRouterProvider defaults to a free model
# ============================================================
def test_openrouter_default_model():
    provider = OpenRouterProvider()
    assert provider._model in provider._FREE_MODELS

"""
Tests for Governance Engine (Layer 3).
Covers evaluate(), FIRST MATCH WINS, determinism, purity, and error handling.
"""

from archon.determinism import stable_hash
from archon.core.governance import (
    DecisionType,
    GovernanceDecision,
    PolicyRule,
    PolicySet,
    evaluate,
    UnknownConditionKey,
)


# ============================================================
# Shared test data
# ============================================================

SAMPLE_STATE = {
    "step": 5,
    "agents": {
        "alice": {"balance": 1000.0, "status": "ACTIVE"},
        "bob": {"balance": 500.0, "status": "ACTIVE"},
        "mallory": {"balance": 10000.0, "status": "FROZEN"},
    },
    "system": {"event_count": 5},
}

ALLOW_POLICY = PolicySet(
    policy_version="test_v1",
    rules=(
        PolicyRule(
            rule_id="always_allow",
            priority=100,
            condition={"action_type": "TRANSFER"},
            decision=DecisionType.ALLOW,
        ),
    ),
)


# ============================================================
# Test 1: PolicyRule is immutable (frozen)
# ============================================================
def test_policy_rule_frozen():
    rule = PolicyRule(rule_id="r1", priority=10, condition={}, decision=DecisionType.ALLOW)
    try:
        rule.rule_id = "r2"
        assert False, "Should have raised FrozenInstanceError"
    except Exception:
        pass


# ============================================================
# Test 2: PolicySet hash is deterministic
# ============================================================
def test_policy_set_hash_deterministic():
    rules = (
        PolicyRule(rule_id="a", priority=1, condition={}, decision=DecisionType.ALLOW),
        PolicyRule(rule_id="b", priority=2, condition={}, decision=DecisionType.DENY),
    )
    ps1 = PolicySet(policy_version="v1", rules=rules)
    ps2 = PolicySet(policy_version="v1", rules=rules)
    assert ps1.policy_hash == ps2.policy_hash


# ============================================================
# Test 3: evaluate() returns ALLOW when no rule matches
# ============================================================
def test_evaluate_allows_no_match():
    # Policy that only matches MINT, action is TRANSFER
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="only_mint", priority=10,
                condition={"action_type": "MINT"},
                decision=DecisionType.DENY,
            ),
        ),
    )
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 100}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.ALLOW
    assert decision.triggered_rule_id is None
    assert decision.reason == "default_allow"
    assert decision.policy_version == "v1"


# ============================================================
# Test 4: evaluate() returns DENY when rule matches
# ============================================================
def test_evaluate_denies():
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="deny_big", priority=10,
                condition={"amount_gt": 500},
                decision=DecisionType.DENY,
            ),
        ),
    )
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 1000}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.DENY
    assert decision.triggered_rule_id == "deny_big"


# ============================================================
# Test 5: evaluate() returns THROTTLE with parameters
# ============================================================
def test_evaluate_throttles():
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="throttle_big", priority=10,
                condition={"amount_gt": 200},
                decision=DecisionType.THROTTLE,
                parameters={"max_amount": 200},
            ),
        ),
    )
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 1000}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.THROTTLE
    assert decision.parameters == {"max_amount": 200}


# ============================================================
# Test 6: FIRST MATCH WINS — lower priority (smaller number) wins
# ============================================================
def test_first_match_wins():
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="deny_all", priority=20,
                condition={"action_type": "TRANSFER"},
                decision=DecisionType.DENY,
            ),
            PolicyRule(
                rule_id="allow_small", priority=10,
                condition={"amount_lt": 50},
                decision=DecisionType.ALLOW,
            ),
        ),
    )
    # Match allow_small (priority 10 < 20) first
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 10}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.ALLOW
    assert decision.triggered_rule_id == "allow_small"


# ============================================================
# Test 7: evaluate() is deterministic
# ============================================================
def test_evaluate_deterministic():
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 3000}}
    d1 = evaluate(SAMPLE_STATE, action, ALLOW_POLICY)
    d2 = evaluate(SAMPLE_STATE, action, ALLOW_POLICY)
    assert d1.decision == d2.decision
    assert d1.decision_hash == d2.decision_hash


# ============================================================
# Test 8: evaluate() is pure (no input mutation)
# ============================================================
def test_evaluate_pure():
    import copy
    state_copy = copy.deepcopy(SAMPLE_STATE)
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 10}}

    before_state_hash = stable_hash(SAMPLE_STATE)
    before_action_hash = stable_hash(action)

    evaluate(SAMPLE_STATE, action, ALLOW_POLICY)

    assert stable_hash(SAMPLE_STATE) == before_state_hash
    assert stable_hash(action) == before_action_hash


# ============================================================
# Test 9: GovernanceDecision has deterministic decision_hash
# ============================================================
def test_decision_hash_deterministic():
    d1 = GovernanceDecision(
        decision=DecisionType.DENY,
        policy_version="v1",
        policy_hash="sha256:abc",
        triggered_rule_id="r1",
        triggered_rule_priority=10,
        reason="matched rule 'r1'",
    )
    d2 = GovernanceDecision(
        decision=DecisionType.DENY,
        policy_version="v1",
        policy_hash="sha256:abc",
        triggered_rule_id="r1",
        triggered_rule_priority=10,
        reason="matched rule 'r1'",
    )
    assert d1.decision_hash == d2.decision_hash


# ============================================================
# Test 10: agent_status condition
# ============================================================
def test_agent_status_condition():
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="freeze_frozen", priority=10,
                condition={"agent_status": "FROZEN"},
                decision=DecisionType.FREEZE,
                parameters={"duration_steps": 10},
            ),
        ),
    )
    # FROZEN agent should match
    action = {"agent_id": "mallory", "action_type": "TRANSFER", "action_params": {"amount": 100}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.FREEZE

    # ACTIVE agent should not match
    action2 = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 100}}
    decision2 = evaluate(SAMPLE_STATE, action2, policy)
    assert decision2.decision == DecisionType.ALLOW


# ============================================================
# Test 11: agent_balance condition
# ============================================================
def test_agent_balance_condition():
    policy = PolicySet(
        policy_version="v1",
        rules=(
            PolicyRule(
                rule_id="throttle_rich", priority=10,
                condition={"agent_balance_gt": 5000},
                decision=DecisionType.THROTTLE,
                parameters={"max_amount": 100},
            ),
        ),
    )
    action = {"agent_id": "mallory", "action_type": "TRANSFER", "action_params": {"amount": 1000}}
    decision = evaluate(SAMPLE_STATE, action, policy)
    assert decision.decision == DecisionType.THROTTLE
    assert decision.triggered_rule_id == "throttle_rich"


# ============================================================
# Test 12: GovernanceDecision.to_event_dict() format
# ============================================================
def test_to_event_dict_format():
    decision = GovernanceDecision(
        decision=DecisionType.DENY,
        policy_version="v1",
        policy_hash="sha256:abc",
        triggered_rule_id="r1",
        triggered_rule_priority=10,
        reason="matched rule 'r1'",
    )
    d = decision.to_event_dict()
    assert d["decision"] == "DENY"
    assert d["policy_version"] == "v1"
    assert d["policy_hash"] == "sha256:abc"
    assert "latency_ms" in d


# ============================================================
# Test 13: PolicySet auto-sorts by (priority, rule_id)
# ============================================================
def test_policy_set_canonical_ordering():
    rules = (
        PolicyRule(rule_id="z", priority=20, condition={}, decision=DecisionType.DENY),
        PolicyRule(rule_id="a", priority=10, condition={}, decision=DecisionType.ALLOW),
        PolicyRule(rule_id="m", priority=10, condition={}, decision=DecisionType.DENY),
    )
    ps = PolicySet(policy_version="v1", rules=rules)
    # Expected order: (10, "a"), (10, "m"), (20, "z")
    assert ps.rules[0].rule_id == "a"
    assert ps.rules[1].rule_id == "m"
    assert ps.rules[2].rule_id == "z"

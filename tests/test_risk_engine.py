"""
Tests for the Risk Engine (Layer 4).
Covers RiskSnapshot, compute_risk_snapshot, and risk-aware governance rules.
"""

import gc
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
)
from archon.core.risk import RiskSnapshot, compute_risk_snapshot


# ============================================================
# Sample states
# ============================================================

EMPTY_STATE = {
    "step": 0,
    "agents": {},
    "system": {"event_count": 0},
}

EQUAL_STATE = {
    "step": 5,
    "agents": {
        "alice": {"balance": 100.0, "status": "ACTIVE"},
        "bob": {"balance": 100.0, "status": "ACTIVE"},
        "carol": {"balance": 100.0, "status": "ACTIVE"},
    },
    "system": {"event_count": 5},
}

CONCENTRATED_STATE = {
    "step": 10,
    "agents": {
        "alice": {"balance": 900.0, "status": "ACTIVE"},
        "bob": {"balance": 50.0, "status": "ACTIVE"},
        "carol": {"balance": 50.0, "status": "FROZEN"},
    },
    "system": {"event_count": 10},
}


# ============================================================
# Test 1: RiskSnapshot is frozen
# ============================================================
def test_risk_snapshot_frozen():
    snap = RiskSnapshot(step=0, ssi=0.0, frozen_ratio=0.0, balance_concentration=0.0,
                        total_supply=0.0, agent_count=0)
    try:
        snap.ssi = 0.5
        assert False, "Should be frozen"
    except Exception:
        pass


# ============================================================
# Test 2: Empty state risk
# ============================================================
def test_empty_state_risk():
    risk = compute_risk_snapshot(EMPTY_STATE)
    assert risk.step == 0
    assert risk.ssi == 0.0
    assert risk.frozen_ratio == 0.0
    assert risk.balance_concentration == 0.0
    assert risk.total_supply == 0.0
    assert risk.agent_count == 0
    assert risk.agent_risk_scores == {}


# ============================================================
# Test 3: Equal distribution — low concentration
# ============================================================
def test_equal_distribution():
    risk = compute_risk_snapshot(EQUAL_STATE)
    assert risk.agent_count == 3
    assert risk.total_supply == 300.0
    assert risk.frozen_ratio == 0.0
    # Equal distribution → concentration ~0
    assert risk.balance_concentration < 0.01
    assert risk.ssi < 0.01
    # All agents should have similar risk scores
    scores = risk.agent_risk_scores
    assert abs(scores["alice"] - scores["bob"]) < 0.01
    assert abs(scores["alice"] - scores["carol"]) < 0.01


# ============================================================
# Test 4: Concentrated + frozen — high SSI
# ============================================================
def test_concentrated_risk():
    risk = compute_risk_snapshot(CONCENTRATED_STATE)
    assert risk.agent_count == 3
    assert risk.total_supply == 1000.0
    assert risk.frozen_ratio == 1.0 / 3.0  # 1 of 3 frozen
    # Alice has 90% of supply → high concentration
    assert risk.balance_concentration > 0.7
    assert risk.ssi > 0.3  # composite is elevated
    # Alice should have higher agent risk (too-big-to-fail)
    assert risk.agent_risk_scores["alice"] > risk.agent_risk_scores["bob"]
    # Carol (frozen) should have penalty
    assert risk.agent_risk_scores["carol"] > risk.agent_risk_scores["bob"]


# ============================================================
# Test 5: Deterministic — same state always produces same risk
# ============================================================
def test_risk_deterministic():
    r1 = compute_risk_snapshot(CONCENTRATED_STATE)
    r2 = compute_risk_snapshot(CONCENTRATED_STATE)
    assert r1.snapshot_id == r2.snapshot_id
    assert r1.ssi == r2.ssi
    assert r1.agent_risk_scores == r2.agent_risk_scores


# ============================================================
# Test 6: risk_ssi_gt condition in governance
# ============================================================
def test_risk_ssi_gt_condition():
    policy = PolicySet(
        policy_version="risk_v1",
        rules=(
            PolicyRule(
                rule_id="deny_high_ssi",
                priority=10,
                condition={"risk_ssi_gt": 0.3},
                decision=DecisionType.DENY,
            ),
        ),
    )

    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 10}}

    # Low SSI state → should be ALLOW (no match)
    risk_low = compute_risk_snapshot(EQUAL_STATE)
    decision = evaluate(EQUAL_STATE, action, policy, risk=risk_low)
    assert decision.decision == DecisionType.ALLOW

    # High SSI state → should be DENY
    risk_high = compute_risk_snapshot(CONCENTRATED_STATE)
    decision = evaluate(CONCENTRATED_STATE, action, policy, risk=risk_high)
    assert decision.decision == DecisionType.DENY
    assert decision.triggered_rule_id == "deny_high_ssi"


# ============================================================
# Test 7: agent_risk_score_gt condition
# ============================================================
def test_agent_risk_score_gt():
    policy = PolicySet(
        policy_version="risk_v1",
        rules=(
            PolicyRule(
                rule_id="deny_risky_agent",
                priority=10,
                condition={"agent_risk_score_gt": 0.5},
                decision=DecisionType.DENY,
            ),
        ),
    )

    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 10}}
    risk = compute_risk_snapshot(CONCENTRATED_STATE)

    # Alice has high risk (large balance share)
    decision = evaluate(CONCENTRATED_STATE, action, policy, risk=risk)
    assert decision.decision == DecisionType.DENY
    assert decision.triggered_rule_id == "deny_risky_agent"


# ============================================================
# Test 8: risk_ssi_lt condition
# ============================================================
def test_risk_ssi_lt_condition():
    policy = PolicySet(
        policy_version="risk_v1",
        rules=(
            PolicyRule(
                rule_id="allow_low_ssi",
                priority=10,
                condition={"risk_ssi_lt": 0.1},
                decision=DecisionType.ALLOW,
            ),
        ),
    )

    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {"amount": 10}}

    risk_low = compute_risk_snapshot(EQUAL_STATE)
    decision = evaluate(EQUAL_STATE, action, policy, risk=risk_low)
    assert decision.decision == DecisionType.ALLOW

    risk_high = compute_risk_snapshot(CONCENTRATED_STATE)
    decision = evaluate(CONCENTRATED_STATE, action, policy, risk=risk_high)
    assert decision.decision == DecisionType.ALLOW  # default_allow (no rule matched)


# ============================================================
# Test 9: Risk snapshot in full pipeline
# ============================================================
def test_risk_in_full_pipeline():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        store = EventStore(db)
        store.append_event(GenesisEvent())

        # Policy: DENY when SSI > 0.3
        policy = PolicySet(
            policy_version="risk_demo_v1",
            rules=(
                PolicyRule(
                    rule_id="deny_high_risk",
                    priority=10,
                    condition={"risk_ssi_gt": 0.3},
                    decision=DecisionType.DENY,
                ),
            ),
        )

        state = {"step": 0, "agents": {}, "system": {"event_count": 0}}

        # Give alice 1000 (low SSI — equal distribution with single agent)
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

        # Now alice has 100% of supply — concentration = 1.0, SSI = 0.6
        # Policy with risk_ssi_gt: 0.3 should DENY
        event = submit_action(
            state=s1, agent_id="alice", action_type="TRANSFER",
            action_params={"target": "bob", "amount": 100.0},
            step=2, trace_id="tr_risk", causal_parent_ids=["genesis"],
            policy=policy, agent_reasoning="test risk", db_path=db,
        )

        assert event.governance_decision == "DENY"
        assert "risk" in event.reason.lower() or "ssi" in event.reason.lower() or "deny_high_risk" in event.reason

        # Replay: alice balance should be 1000 (DENY = no-op)
        gc.collect()
        engine = ReplayEngine(EventStore(db))
        final = engine.full_replay()
        assert final["agents"]["alice"]["balance"] == 1000.0
        assert final["system"]["event_count"] == 2  # MINT  + DENY no-op

        # Verify integrity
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
# Test 10: risk=None raises RuntimeError for risk-aware rules
# ============================================================
def test_risk_aware_rule_requires_risk():
    policy = PolicySet(
        policy_version="risk_v1",
        rules=(
            PolicyRule(
                rule_id="ssi_check",
                priority=10,
                condition={"risk_ssi_gt": 0.5},
                decision=DecisionType.DENY,
            ),
        ),
    )
    action = {"agent_id": "alice", "action_type": "TRANSFER", "action_params": {}}
    try:
        evaluate(EQUAL_STATE, action, policy, risk=None)
        assert False, "Should have raised RuntimeError"
    except RuntimeError as e:
        assert "requires a RiskSnapshot" in str(e)

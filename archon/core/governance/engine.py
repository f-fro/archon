"""
Governance Engine — pure function for deterministic transition admissibility.

Contract:
    evaluate(state, action, risk, policies) -> GovernanceDecision
        - pure function: no side effects, no state mutation, no DB, no RNG
        - risk parameter: RiskSnapshot or None (risk-aware rules require non-None)
        - rules evaluated in (priority, rule_id) order
        - FIRST MATCH WINS: first matching rule's decision is final
        - no match -> ALLOW (default_allow)

    evaluate() is called by Experiment Runtime BEFORE append_event.
    ReplayEngine NEVER calls evaluate() — it only reconstructs history.
"""

from typing import Any, Dict, Optional

from archon.determinism import stable_hash
from archon.core.governance.models import (
    DecisionType,
    GovernanceDecision,
    PolicyRule,
    PolicySet,
    VALID_CONDITION_KEYS,
)
from archon.core.replay.state_reducer import StateSnapshot
from archon.core.risk.models import RiskSnapshot


def evaluate(
    state: StateSnapshot,
    action: Dict[str, Any],
    policies: PolicySet,
    risk: Optional[RiskSnapshot] = None,
) -> GovernanceDecision:
    """
    Evaluate a proposed action against a policy set.

    Args:
        state: Immutable StateSnapshot before the action.
        action: Proposed action dict. Must contain 'agent_id', 'action_type', 'action_params'.
        policies: Immutable PolicySet to evaluate against.
        risk: RiskSnapshot or None. Required for risk-aware conditions (risk_ssi_*).

    Returns:
        GovernanceDecision — deterministic, immutable, independently hashable.
    """
    for rule in policies.rules:
        if _matches(rule.condition, state, action, risk):
            return GovernanceDecision(
                decision=rule.decision,
                policy_version=policies.policy_version,
                policy_hash=policies.policy_hash,
                triggered_rule_id=rule.rule_id,
                triggered_rule_priority=rule.priority,
                reason=f"matched rule '{rule.rule_id}'",
                parameters=dict(rule.parameters),
            )

    # Default: no rule matched
    return GovernanceDecision(
        decision=DecisionType.ALLOW,
        policy_version=policies.policy_version,
        policy_hash=policies.policy_hash,
        triggered_rule_id=None,
        triggered_rule_priority=None,
        reason="default_allow",
    )


def _matches(
    condition: Dict[str, Any],
    state: StateSnapshot,
    action: Dict[str, Any],
    risk: Optional[RiskSnapshot] = None,
) -> bool:
    """
    Evaluate a single condition dict against the current state, action, and risk snapshot.
    All conditions must match (AND semantics).
    """
    agent_id = action.get("agent_id", "")
    action_params = action.get("action_params", {})
    action_type = action.get("action_type", "")
    agent = state.get("agents", {}).get(agent_id, {})

    for key, value in condition.items():
        if key == "action_type":
            if action_type != value:
                return False

        elif key == "amount_gt":
            amount = action_params.get("amount", action_params.get("amount_in", 0))
            if not (isinstance(amount, (int, float)) and amount > value):
                return False

        elif key == "amount_lt":
            amount = action_params.get("amount", action_params.get("amount_in", 0))
            if not (isinstance(amount, (int, float)) and amount < value):
                return False

        elif key == "agent_status":
            if agent.get("status") != value:
                return False

        elif key == "agent_balance_gt":
            balance = agent.get("balance", 0.0)
            if not (isinstance(balance, (int, float)) and balance > value):
                return False

        elif key == "agent_balance_lt":
            balance = agent.get("balance", 0.0)
            if not (isinstance(balance, (int, float)) and balance < value):
                return False

        elif key == "risk_ssi_gt":
            if risk is None:
                raise RuntimeError("risk_ssi_gt condition requires a RiskSnapshot")
            if not (isinstance(risk.ssi, (int, float)) and risk.ssi > value):
                return False

        elif key == "risk_ssi_lt":
            if risk is None:
                raise RuntimeError("risk_ssi_lt condition requires a RiskSnapshot")
            if not (isinstance(risk.ssi, (int, float)) and risk.ssi < value):
                return False

        elif key == "agent_risk_score_gt":
            if risk is None:
                raise RuntimeError("agent_risk_score_gt condition requires a RiskSnapshot")
            agent_score = risk.agent_risk_scores.get(agent_id, 0.0)
            if not (isinstance(agent_score, (int, float)) and agent_score > value):
                return False

        else:
            raise RuntimeError(
                f"Unknown condition key '{key}' encountered at evaluate(). "
                f"This should have been rejected at policy load time."
            )

    return True

"""
Governance Engine data models.
All models are frozen/immutable for deterministic replay safety.
"""

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from archon.determinism import stable_hash


class DecisionType(str, Enum):
    """Governance decision types. Not extensible without version bump."""
    ALLOW = "ALLOW"
    DENY = "DENY"
    THROTTLE = "THROTTLE"
    FREEZE = "FREEZE"
    SANDBOX = "SANDBOX"


# Known condition keys validated at load time — v0.1 conditions only.
VALID_CONDITION_KEYS = frozenset({
    "action_type",
    "amount_gt",
    "amount_lt",
    "agent_status",
    "agent_balance_gt",
    "agent_balance_lt",
    # Risk-aware conditions (Layer 4)
    "risk_ssi_gt",
    "risk_ssi_lt",
    "agent_risk_score_gt",
})


@dataclass(frozen=True)
class PolicyRule:
    """
    A single governance rule.
    Immutable, ordered by (priority, rule_id) for deterministic evaluation.
    """
    rule_id: str
    priority: int
    condition: Dict[str, Any]
    decision: DecisionType
    parameters: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.decision, DecisionType):
            raise TypeError(f"decision must be a DecisionType enum, got {self.decision!r}")

    def to_dict(self) -> Dict[str, Any]:
        """Canonical dict representation for hashing."""
        return {
            "rule_id": self.rule_id,
            "priority": self.priority,
            "condition": dict(sorted(self.condition.items())),
            "decision": self.decision.value,
            "parameters": dict(sorted(self.parameters.items())),
        }


@dataclass(frozen=True)
class PolicySet:
    """
    An immutable, ordered collection of governance rules.
    Rules are automatically sorted by (priority, rule_id) at construction.
    """
    policy_version: str
    rules: Tuple[PolicyRule, ...]

    def __post_init__(self):
        # Enforce canonical ordering at construction
        object.__setattr__(self, "rules", tuple(
            sorted(self.rules, key=lambda r: (r.priority, r.rule_id))
        ))

    @property
    def policy_hash(self) -> str:
        """Deterministic hash of the entire policy set."""
        return stable_hash({
            "policy_version": self.policy_version,
            "rules": [r.to_dict() for r in self.rules],
        })


@dataclass(frozen=True)
class GovernanceDecision:
    """
    The result of evaluating a proposed action against a policy set.
    Independenthashable for governance audit and counterfactual comparison.
    """
    decision: DecisionType
    policy_version: str
    policy_hash: str
    triggered_rule_id: Optional[str]
    triggered_rule_priority: Optional[int]
    reason: str
    parameters: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.decision, DecisionType):
            raise TypeError(f"decision must be a DecisionType enum, got {self.decision!r}")

    @property
    def decision_hash(self) -> str:
        """Independent hash of the governance decision for auditability."""
        return stable_hash({
            "decision": self.decision.value,
            "policy_version": self.policy_version,
            "policy_hash": self.policy_hash,
            "triggered_rule_id": self.triggered_rule_id,
            "triggered_rule_priority": self.triggered_rule_priority,
            "reason": self.reason,
            "parameters": dict(sorted(self.parameters.items())),
        })

    def to_event_dict(self) -> Dict[str, Any]:
        """
        Convert to a dict compatible with append_event's governance_decision parameter.
        """
        return {
            "decision": self.decision.value,
            "policy_version": self.policy_version,
            "policy_hash": self.policy_hash,
            "reason": self.reason,
            "latency_ms": 0,
        }

"""
Governance policy loader — deterministic loading from YAML files.

Contracts:
    - load_policy(path) -> PolicySet: immutable, hash-verified
    - All unknown condition keys rejected at load time (fail fast)
    - Canonical ordering enforced at construction
"""

from pathlib import Path
from typing import Any, Dict, List

from archon.core.governance.exceptions import UnknownConditionKey
from archon.core.governance.models import (
    DecisionType,
    PolicyRule,
    PolicySet,
    VALID_CONDITION_KEYS,
)


def load_policy(path: str) -> PolicySet:
    """
    Load a PolicySet from a YAML file.

    Args:
        path: Path to the YAML policy file.

    Returns:
        Immutable PolicySet with deterministically ordered rules.

    Raises:
        FileNotFoundError: If the policy file does not exist.
        UnknownConditionKey: If any rule contains an unsupported condition key.
        ValueError: If the YAML structure is invalid.
    """
    try:
        import yaml
    except ImportError:
        raise ImportError(
            "PyYAML is required to load policy files. "
            "Install it with: pip install pyyaml"
        )

    path_obj = Path(path)
    with open(path_obj, "r") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        raise ValueError(f"Policy file must contain a YAML mapping, got {type(data).__name__}")

    policy_version = data.get("policy_version")
    if not isinstance(policy_version, str) or not policy_version:
        raise ValueError("policy_version is required and must be a non-empty string")

    raw_rules = data.get("rules", [])
    if not isinstance(raw_rules, list):
        raise ValueError("rules must be a list")

    rules = []
    for i, raw in enumerate(raw_rules):
        rule = _parse_rule(raw, i)
        rules.append(rule)

    return PolicySet(policy_version=policy_version, rules=tuple(rules))


def _parse_rule(raw: Dict[str, Any], index: int) -> PolicyRule:
    """Parse and validate a single rule from raw YAML dict."""
    rule_id = raw.get("rule_id")
    if not isinstance(rule_id, str) or not rule_id:
        raise ValueError(f"Rule at index {index} is missing 'rule_id'")

    priority = raw.get("priority", 100)
    if not isinstance(priority, int):
        raise ValueError(f"Rule '{rule_id}': 'priority' must be an int")

    condition = raw.get("condition", {})
    if not isinstance(condition, dict):
        raise ValueError(f"Rule '{rule_id}': 'condition' must be a dict")

    # Validate all condition keys at load time
    for key in condition:
        if key not in VALID_CONDITION_KEYS:
            raise UnknownConditionKey(rule_id, key)

    decision_raw = raw.get("decision")
    if not isinstance(decision_raw, str):
        raise ValueError(f"Rule '{rule_id}': 'decision' is required and must be a string")
    try:
        decision = DecisionType(decision_raw)
    except ValueError:
        valid = [d.value for d in DecisionType]
        raise ValueError(
            f"Rule '{rule_id}': invalid decision '{decision_raw}'. "
            f"Must be one of {valid}"
        )

    parameters = raw.get("parameters", {})
    if not isinstance(parameters, dict):
        raise ValueError(f"Rule '{rule_id}': 'parameters' must be a dict")

    return PolicyRule(
        rule_id=rule_id,
        priority=priority,
        condition=condition,
        decision=decision,
        parameters=parameters,
    )

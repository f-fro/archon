"""
Tests for Governance Policy Loader (Layer 3).
"""

import os
import tempfile
import yaml

from archon.core.governance import load_policy, UnknownConditionKey
from archon.core.governance.models import DecisionType


# ============================================================
# Test 1: Load valid policy from YAML
# ============================================================
def test_load_policy_yaml():
    yaml_content = """
policy_version: "test_v1"
rules:
  - rule_id: max_transfer
    priority: 10
    condition:
      action_type: TRANSFER
      amount_gt: 1000
    decision: THROTTLE
    parameters:
      max_amount: 500
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        policy = load_policy(path)
        assert policy.policy_version == "test_v1"
        assert len(policy.rules) == 1
        assert policy.rules[0].rule_id == "max_transfer"
        assert policy.rules[0].decision == DecisionType.THROTTLE
        assert policy.rules[0].parameters == {"max_amount": 500}
    finally:
        os.unlink(path)


# ============================================================
# Test 2: Policy hash stable after reload
# ============================================================
def test_policy_hash_after_load():
    yaml_content = """
policy_version: "hash_test_v1"
rules:
  - rule_id: r1
    priority: 5
    condition:
      action_type: MINT
    decision: ALLOW
  - rule_id: r2
    priority: 10
    condition:
      agent_status: FROZEN
    decision: FREEZE
    parameters:
      duration_steps: 20
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        p1 = load_policy(path)
        p2 = load_policy(path)
        assert p1.policy_hash == p2.policy_hash
        assert p1.policy_hash.startswith("sha256:")
    finally:
        os.unlink(path)


# ============================================================
# Test 3: Unknown condition key rejected at load time
# ============================================================
def test_load_invalid_condition_key():
    yaml_content = """
policy_version: "bad_v1"
rules:
  - rule_id: r1
    priority: 10
    condition:
      agent_fragility_gt: 0.9
    decision: FREEZE
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        path = f.name

    try:
        try:
            load_policy(path)
            assert False, "Should have raised UnknownConditionKey"
        except UnknownConditionKey as e:
            assert "agent_fragility_gt" in str(e)
            assert "r1" in str(e)
    finally:
        os.unlink(path)

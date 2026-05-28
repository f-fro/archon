"""
Tests for the DeFi Domain Adapter (Layer 5).
Tests state handlers, oracle bridge, governance templates, and demo scenario.
"""

import tempfile
from datetime import datetime, timezone

from archon.determinism import stable_hash
from archon.core.events.models import SystemicEvent
from archon.core.replay.state_reducer import reduce_state, _genesis_state
from archon.core.replay.exceptions import InvalidTransition
from archon.core.governance.models import PolicySet, PolicyRule, DecisionType

# Import DeFi adapter (auto-registers handlers)
from archon.domains.defi.adapter import (
    apply_swap,
    apply_add_liquidity,
    apply_oracle_update,
    DeFiOracleBridge,
    defi_policy_templates,
    register_defi_handlers,
    DEFI_DISPATCH_ENTRIES,
)


# Register DeFi handlers before tests
register_defi_handlers()


def _make_event(
    step: int,
    agent_id: str,
    action_type: str,
    action_params: dict,
    state_before: dict,
    state_after: dict,
    governance_decision: str = "ALLOW",
) -> SystemicEvent:
    sb_hash = stable_hash(state_before)
    sa_hash = stable_hash(state_after)
    return SystemicEvent(
        event_id=f"evt_defi_{step}",
        event_version="1.0",
        timestamp=datetime.fromtimestamp(step, tz=timezone.utc),
        step=step,
        trace_id=f"tr_{step}",
        causal_parent_ids=["_ROOT_"],
        agent_id=agent_id,
        action_type=action_type,
        action_params=action_params,
        governance_decision=governance_decision,
        policy_version="defi_test_v1",
        policy_hash="sha256:" + "0" * 64,
        reason="defi test",
        latency_ms=0,
        risk_snapshot_ref=None,
        state_before_hash=sb_hash,
        state_after_hash=sa_hash,
    )


# ============================================================
# Test SWAP handler
# ============================================================
def test_swap_reducer():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 1000.0, "status": "ACTIVE", "tokens": {"TOKEN_A": 5000.0, "TOKEN_B": 0.0}},
            "bob": {"balance": 500.0, "status": "ACTIVE", "tokens": {"TOKEN_A": 100.0, "TOKEN_B": 200.0}},
        },
        "pool": {"TOKEN_A": 100000.0, "TOKEN_B": 100000.0},
        "system": {"event_count": 0},
    }

    state_after = apply_swap(prev, "alice", {"token_in": "TOKEN_A", "token_out": "TOKEN_B", "amount_in": 100.0, "price": 2.0})
    assert state_after["agents"]["alice"]["tokens"]["TOKEN_A"] == 4900.0  # sold 100
    assert state_after["agents"]["alice"]["tokens"]["TOKEN_B"] == 200.0   # received 100*2
    assert state_after["pool"]["TOKEN_A"] == 100100.0  # pool received 100
    assert state_after["pool"]["TOKEN_B"] == 99800.0   # pool gave 200


# ============================================================
# Test ADD_LIQUIDITY handler
# ============================================================
def test_add_liquidity_reducer():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 1000.0, "status": "ACTIVE", "tokens": {"TOKEN_A": 50000.0, "TOKEN_B": 50000.0}},
        },
        "pool": {"TOKEN_A": 100000.0, "TOKEN_B": 100000.0},
        "system": {"event_count": 0},
    }

    state_after = apply_add_liquidity(prev, "alice", {"amount_a": 10000.0, "amount_b": 10000.0})
    assert state_after["agents"]["alice"]["tokens"]["TOKEN_A"] == 40000.0
    assert state_after["agents"]["alice"]["tokens"]["TOKEN_B"] == 40000.0
    assert state_after["pool"]["TOKEN_A"] == 110000.0
    assert state_after["pool"]["TOKEN_B"] == 110000.0
    assert state_after["agents"]["alice"]["lp_shares"] > 0


# ============================================================
# Test ORACLE_UPDATE handler
# ============================================================
def test_oracle_update_reducer():
    prev = {
        "step": 0,
        "agents": {},
        "oracle": {"TOKEN_A/TOKEN_B": 1.0},
        "system": {"event_count": 0},
    }

    state_after = apply_oracle_update(prev, "system", {"pair": "TOKEN_A/TOKEN_B", "price": 0.50})
    assert state_after["oracle"]["TOKEN_A/TOKEN_B"] == 0.50


# ============================================================
# Test DeFi action goes through reduce_state (full dispatch)
# ============================================================
def test_defi_dispatch_through_reduce_state():
    prev = {
        "step": 0,
        "agents": {
            "alice": {"balance": 1000.0, "status": "ACTIVE", "tokens": {"TOKEN_A": 500.0, "TOKEN_B": 0.0}},
        },
        "pool": {"TOKEN_A": 100000.0, "TOKEN_B": 100000.0},
        "system": {"event_count": 0},
    }

    event = _make_event(1, "alice", "SWAP",
                        {"token_in": "TOKEN_A", "token_out": "TOKEN_B", "amount_in": 50.0, "price": 1.0},
                        prev, prev)
    result = reduce_state(prev, event, verify_hash=False)
    assert result["agents"]["alice"]["tokens"]["TOKEN_A"] == 450.0
    assert result["agents"]["alice"]["tokens"]["TOKEN_B"] == 50.0


# ============================================================
# Test DeFiOracleBridge
# ============================================================
def test_oracle_bridge():
    bridge = DeFiOracleBridge()

    # Record price
    bridge.record_price("ETH/USD", 2000.0, step=1)
    assert bridge.get_price("ETH/USD", step=1) == 2000.0

    # Price available at later step
    assert bridge.get_price("ETH/USD", step=5) == 2000.0

    # Price available at or after first record
    assert bridge.get_price("ETH/USD", step=0) is None  # step 0 is before step 1
    assert bridge.get_price("ETH/USD", step=1) == 2000.0  # exactly at first record

    # Synthetic crash
    bridge.synthetic_crash("ETH/USD", crash_to=0.01, at_step=10)
    assert bridge.get_price("ETH/USD", step=10) == 0.01

    # Unknown pair
    assert bridge.get_price("BTC/USD", step=1) is None


# ============================================================
# Test governance templates
# ============================================================
def test_defi_policy_templates():
    templates = defi_policy_templates()
    assert "basic_liquidity" in templates
    assert "stablecoin_peg" in templates
    assert "lending_protocol" in templates

    # Templates are valid YAML
    import yaml
    for name, content in templates.items():
        parsed = yaml.safe_load(content)
        assert "policy_version" in parsed
        assert "rules" in parsed
        assert len(parsed["rules"]) > 0


# ============================================================
# Test DEMI_DISPATCH_ENTRIES contains all action types
# ============================================================
def test_defi_dispatch_entries():
    expected = {"SWAP", "ADD_LIQUIDITY", "ORACLE_UPDATE",
                "FLASH_LOAN", "REMOVE_LIQUIDITY", "LIQUIDATE",
                "BORROW", "REPAY"}
    assert set(DEFI_DISPATCH_ENTRIES.keys()) == expected


# ============================================================
# Test flash loan demo runs end-to-end
# ============================================================
def test_flash_loan_demo():
    import tempfile
    from archon.domains.defi import run_flash_loan_demo

    db_path = tempfile.mktemp(suffix=".sqlite")
    result = run_flash_loan_demo(db_path, seed=42)

    assert "state" in result
    assert "events" in result
    assert "cost" in result
    assert len(result["events"]) == 10  # 7 normal + 1 oracle crash + 1 flash loan + 1 swap
    assert "attacker" in result["state"].get("agents", {})


# ============================================================
# Test init scaffolds correct files
# ============================================================
def test_defi_init_scaffold():
    import os
    import tempfile
    from archon.cli import _scaffold_defi

    tmpdir = tempfile.mkdtemp()
    rc = _scaffold_defi(tmpdir)
    assert rc == 0
    assert os.path.exists(os.path.join(tmpdir, "defi_protocol.yaml"))
    assert os.path.exists(os.path.join(tmpdir, "run_audit.py"))

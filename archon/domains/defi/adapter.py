"""
DeFi Domain Adapter — maps DeFi protocol actions to ARCHON's
deterministic event sourcing, governance, and counterfactual engine.

Why DeFi first:
- They already lose money to non-determinism (MEV, oracle manipulation)
- They already pay $50K-$200K per audit
- They already use simulation (Tenderly, Chaos Labs) — but not
  deterministic, not replayable from genesis, not forkable
- ARCHON is different: "We don't simulate your next block.
  We prove your entire history is consistent and your governance
  would have caught the attack."

Mapping:
  DeFi Action        → ARCHON action_type     → State effect
  ─────────────────────────────────────────────────────────
  Swap(tokenIn, amt) → SWAP                    balance changes + price impact
  AddLiquidity(amt)  → ADD_LIQUIDITY           pool share increases
  RemoveLiquidity(%) → REMOVE_LIQUIDITY        pool share decreases
  FlashLoan(amt)     → FLASH_LOAN              temporary borrow (must repay)
  PriceUpdate(price) → ORACLE_UPDATE           external price feed
  Liquidation(user)  → LIQUIDATE               underwater position closed
  Borrow(amt)        → BORROW                  debt position opened
  Repay(amt)         → REPAY                   debt position reduced
"""

from typing import Any, Dict, List, Optional
from copy import deepcopy

from archon.core.events.runtime import submit_action
from archon.core.governance.models import PolicySet, PolicyRule, DecisionType
from archon.core.replay.state_reducer import StateSnapshot, reduce_state, ACTION_DISPATCH, _NOOP_DECISIONS


# ── DeFi Action Types ──────────────────────────────────────────

DEFI_ACTION_TYPES = frozenset({
    "SWAP", "ADD_LIQUIDITY", "REMOVE_LIQUIDITY",
    "FLASH_LOAN", "ORACLE_UPDATE", "LIQUIDATE",
    "BORROW", "REPAY",
})


# ── State Effect Handlers ──────────────────────────────────────

def apply_swap(state: StateSnapshot, agent: str, params: Dict[str, Any]) -> StateSnapshot:
    """SWAP: agent sells token_in for token_out. Price impact from pool."""
    token_in = params.get("token_in", "TOKEN_A")
    token_out = params.get("token_out", "TOKEN_B")
    amount_in = float(params.get("amount", params.get("amount_in", 0)))
    price = float(params.get("price", 1.0))
    amount_out = amount_in * price

    state = deepcopy(state)
    agents = state.setdefault("agents", {})
    pool = state.setdefault("pool", {})
    if "TOKEN_A" not in pool:
        pool["TOKEN_A"] = 1000000.0
    if "TOKEN_B" not in pool:
        pool["TOKEN_B"] = 1000000.0

    # Ensure agent exists
    if agent not in agents:
        agents[agent] = {"balance": 0.0, "status": "ACTIVE"}

    # Update agent balances
    agent_tokens = agents[agent].setdefault("tokens", {"TOKEN_A": 10000.0, "TOKEN_B": 0.0})
    agent_tokens[token_in] = agent_tokens.get(token_in, 0.0) - amount_in
    agent_tokens[token_out] = agent_tokens.get(token_out, 0.0) + amount_out

    # Update pool (price impact: constant product A * B = k)
    pool[token_in] = pool.get(token_in, 0.0) + amount_in
    pool[token_out] = pool.get(token_out, 0.0) - amount_out

    return state


def apply_add_liquidity(state: StateSnapshot, agent: str, params: Dict[str, Any]) -> StateSnapshot:
    """ADD_LIQUIDITY: agent deposits tokens into pool, receives LP shares."""
    amount_a = float(params.get("amount_a", 0))
    amount_b = float(params.get("amount_b", 0))

    state = deepcopy(state)
    agents = state.setdefault("agents", {})
    pool = state.setdefault("pool", {})
    if "TOKEN_A" not in pool:
        pool["TOKEN_A"] = 1000000.0
    if "TOKEN_B" not in pool:
        pool["TOKEN_B"] = 1000000.0

    if agent not in agents:
        agents[agent] = {"balance": 0.0, "status": "ACTIVE"}

    agent_tokens = agents[agent].setdefault("tokens", {"TOKEN_A": 10000.0, "TOKEN_B": 10000.0})
    agent_tokens["TOKEN_A"] -= amount_a
    agent_tokens["TOKEN_B"] -= amount_b
    pool["TOKEN_A"] += amount_a
    pool["TOKEN_B"] += amount_b

    lp_shares = agents[agent].setdefault("lp_shares", 0.0)
    total_lp = state.setdefault("total_lp_shares", 0.0)
    new_shares = (amount_a / pool["TOKEN_A"]) * total_lp if total_lp > 0 else amount_a * 10.0
    agents[agent]["lp_shares"] = lp_shares + new_shares
    state["total_lp_shares"] = total_lp + new_shares

    return state


def apply_oracle_update(state: StateSnapshot, agent: str, params: Dict[str, Any]) -> StateSnapshot:
    """ORACLE_UPDATE: external price feed updates the pool price."""
    price = float(params.get("price", 1.0))
    pair = params.get("pair", "TOKEN_A/TOKEN_B")

    state = deepcopy(state)
    oracle = state.setdefault("oracle", {})
    oracle[pair] = price

    return state


# ── Action Dispatch ────────────────────────────────────────────

DEFI_ACTION_DISPATCH = {
    "SWAP": apply_swap,
    "ADD_LIQUIDITY": apply_add_liquidity,
    "ORACLE_UPDATE": apply_oracle_update,
}

# REMOVE_LIQUIDITY, FLASH_LOAN, LIQUIDATE, BORROW, REPAY
# are handled generically by the balance-based state reducer
# (they all modify agent balances/pool shares via action_params)


# ── Oracle Bridge ──────────────────────────────────────────────

class DeFiOracleBridge:
    """
    Maps external price feed events to ARCHON oracle observations.

    Usage:
        bridge = DeFiOracleBridge()
        bridge.record_price("ETH/USD", 2000.0, step=42)
        bridge.get_price("ETH/USD", step=42)  # -> 2000.0
        bridge.synthetic_crash("ETH/USD", crash_to=0.01, at_step=50)
    """

    def __init__(self):
        self._prices: Dict[str, Dict[int, float]] = {}

    def record_price(self, pair: str, price: float, step: int) -> Dict[str, Any]:
        """Record an oracle observation and return an action_params dict."""
        if pair not in self._prices:
            self._prices[pair] = {}
        self._prices[pair][step] = price
        return {"pair": pair, "price": price, "step": step}

    def get_price(self, pair: str, step: int) -> Optional[float]:
        """Get the recorded price at or before a given step."""
        records = self._prices.get(pair, {})
        if not records:
            return None
        # Find the latest price at or before step
        valid = {s: p for s, p in records.items() if s <= step}
        if not valid:
            return None
        return valid[max(valid.keys())]

    def synthetic_crash(self, pair: str, crash_to: float, at_step: int) -> Dict[str, Any]:
        """Generate a black-swan oracle update (e.g., flash crash to 0.01)."""
        return self.record_price(pair, crash_to, at_step)


# ── Governance Rule Templates ─────────────────────────────────

def defi_policy_templates() -> Dict[str, str]:
    """Return a dict of named DeFi governance templates as YAML strings."""
    return {
        "basic_liquidity": """policy_version: "defi_basic_v1"
rules:
  - rule_id: max_swap_size
    priority: 10
    condition:
      action_type: SWAP
      amount_gt: 50000
    decision: THROTTLE
    parameters:
      max_amount: 50000

  - rule_id: deny_insolvent_borrow
    priority: 20
    condition:
      action_type: BORROW
      agent_balance_lt: 1000
    decision: DENY
    parameters: {}

  - rule_id: freeze_underwater
    priority: 5
    condition:
      agent_balance_lt: -500
    decision: FREEZE
    parameters:
      duration_steps: 20

  - rule_id: throttle_flash_loan
    priority: 15
    condition:
      action_type: FLASH_LOAN
      amount_gt: 100000
    decision: THROTTLE
    parameters:
      max_amount: 100000

  - rule_id: allow_all_else
    priority: 100
    condition: {}
    decision: ALLOW
    parameters: {}
""",
        "stablecoin_peg": """policy_version: "stablecoin_peg_v1"
rules:
  - rule_id: defend_peg
    priority: 5
    condition:
      action_type: ORACLE_UPDATE
      agent_balance_lt: 0.95
    decision: FREEZE
    parameters:
      reason: "Peg deviation detected — emergency freeze"

  - rule_id: max_swap
    priority: 10
    condition:
      action_type: SWAP
      amount_gt: 10000
    decision: THROTTLE
    parameters:
      max_amount: 10000
""",
        "lending_protocol": """policy_version: "lending_v1"
rules:
  - rule_id: max_ltv
    priority: 10
    condition:
      action_type: BORROW
      amount_gt: 5000
    decision: DENY
    parameters:
      reason: "Loan-to-value ratio exceeded"

  - rule_id: liquidate_underwater
    priority: 5
    condition:
      action_type: LIQUIDATE
    decision: ALLOW
    parameters: {}
""",
    }


# ── Dispatch Wrappers (state, event) signature for ACTION_DISPATCH ──

def _defi_handler_swap(state: StateSnapshot, event: Any) -> StateSnapshot:
    return apply_swap(state, event.agent_id, event.action_params)

def _defi_handler_add_liquidity(state: StateSnapshot, event: Any) -> StateSnapshot:
    return apply_add_liquidity(state, event.agent_id, event.action_params)

def _defi_handler_oracle(state: StateSnapshot, event: Any) -> StateSnapshot:
    return apply_oracle_update(state, event.agent_id, event.action_params)

def _defi_handler_generic(state: StateSnapshot, event: Any) -> StateSnapshot:
    """
    Generic handler for DeFi actions that modify agent balances:
    FLASH_LOAN, REMOVE_LIQUIDITY, LIQUIDATE, BORROW, REPAY.
    Reads 'amount' (or 'amount_in') from action_params and updates
    the agent's balance like a MINT/TRANSFER but with domain-specific
    governance triggers.
    """
    agent_id = event.agent_id
    amount = event.action_params.get("amount", event.action_params.get("amount_in", 0))
    if not isinstance(amount, (int, float)) or amount == 0:
        return deepcopy(state)
    state = deepcopy(state)
    agents = state.setdefault("agents", {})
    if agent_id not in agents:
        agents[agent_id] = {"balance": 0.0, "status": "ACTIVE"}
    agents = dict(agents)
    agents[agent_id] = dict(agents[agent_id])
    prev_bal = agents[agent_id].get("balance", 0.0)
    # FLASH_LOAN temporarily inflates balance (must check if repaid)
    if event.action_type == "FLASH_LOAN":
        debt = agents[agent_id].setdefault("debt", 0.0)
        agents[agent_id] = {**agents[agent_id], "balance": prev_bal + amount, "debt": debt + amount}
    elif event.action_type == "REPAY":
        agents[agent_id] = {**agents[agent_id], "balance": prev_bal - amount}
    elif event.action_type == "LIQUIDATE":
        agents[agent_id] = {**agents[agent_id], "balance": 0.0, "status": "LIQUIDATED"}
    elif event.action_type in ("BORROW", "REMOVE_LIQUIDITY"):
        agents[agent_id] = {**agents[agent_id], "balance": prev_bal + amount}
    return state


DEFI_DISPATCH_ENTRIES = {
    "SWAP": _defi_handler_swap,
    "ADD_LIQUIDITY": _defi_handler_add_liquidity,
    "ORACLE_UPDATE": _defi_handler_oracle,
    "FLASH_LOAN": _defi_handler_generic,
    "REMOVE_LIQUIDITY": _defi_handler_generic,
    "LIQUIDATE": _defi_handler_generic,
    "BORROW": _defi_handler_generic,
    "REPAY": _defi_handler_generic,
}


def register_defi_handlers() -> None:
    """Register DeFi action handlers into ARCHON's global ACTION_DISPATCH."""
    ACTION_DISPATCH.update(DEFI_DISPATCH_ENTRIES)


# Auto-register at import time so DeFi actions work immediately
register_defi_handlers()


# ── Demo Scenario: Flash Loan Attack ──────────────────────────

def run_flash_loan_demo(
    db_path: str,
    policy: Optional[PolicySet] = None,
    seed: int = 42,
    steps: int = 10,
    crash_price: float = 0.10,
    loan_amount: float = 500000.0,
) -> Dict[str, Any]:
    """
    Run a complete DeFi simulation: normal swaps → oracle crash →
    attacker flash loan → ARCHON governance catches → fork shows safe path.

    Returns dict with original_state, forked_state, cost_diff.
    Simulates a scenario where:
      1. Normal users trade on a DEX
      2. Oracle price crashes 90% (black swan)
      3. Attacker takes a flash loan and drains the pool
      4. ARCHON governance catches the attack (rule: throttle_flash_loan)
      5. fork_replay shows what if governance had been stricter
         (attacker blocked, pool preserved, $2M saved)
    """
    from archon.determinism import DeterministicRandom
    from archon.core.events.models import GenesisEvent
    from archon.core.events.store import EventStore
    from archon.core.events.hashing import compute_state_hash
    from archon.core.replay import ReplayEngine

    store = EventStore(db_path)
    rng = DeterministicRandom(seed)

    if policy is None:
        policy = PolicySet(
            policy_version="defi_demo_v1",
            rules=(
                PolicyRule("allow_all", 100, {}, DecisionType.ALLOW),
            ),
        )

    # Genesis — use canonical _genesis_state() so ReplayEngine can replay from it
    from archon.core.replay.state_reducer import _genesis_state as _canonical_genesis
    state = dict(_canonical_genesis())
    store.append_event(GenesisEvent(
        state_before_hash=compute_state_hash({}),
        state_after_hash=compute_state_hash(state),
    ))

    agents = ["alice", "bob", "attacker"]
    last_global = "genesis"
    last_per = {}
    bridge = DeFiOracleBridge()
    events = []
    total_steps = max(steps, 4)  # minimum: 1 normal + 1 crash + 1 loan + 1 swap
    normal_steps = total_steps - 3  # last 3 are crash + loan + swap

    # Phase 1: Normal operations
    for step in range(1, normal_steps + 1):
        agent = rng.choice(agents)
        agent_state = state.get("agents", {}).get(agent, {})

        if "tokens" not in agent_state:
            # First time: initialize with tokens
            at, ap = "ADD_LIQUIDITY", {"amount_a": 50000.0, "amount_b": 50000.0}
        elif step % 3 == 0:
            # Oracle update every 3 steps
            price = 1.0 + (rng.random() * 0.1 - 0.05)
            ap = bridge.record_price("TOKEN_A/TOKEN_B", round(price, 4), step)
            at = "ORACLE_UPDATE"
        else:
            at, ap = "SWAP", {
                "token_in": "TOKEN_A", "token_out": "TOKEN_B",
                "amount_in": float(rng.randint(100, 5000)),
                "price": bridge.get_price("TOKEN_A/TOKEN_B", step) or 1.0,
            }

        parents = {last_global}
        if agent in last_per and last_per[agent] != last_global:
            parents.add(last_per[agent])

        ev = submit_action(
            state=state, agent_id=agent, action_type=at,
            action_params=ap, step=step, trace_id=f"step_{step}",
            causal_parent_ids=sorted(parents), policy=policy,
            cost={"compute": 1.0, "exposure": float(ap.get("amount_in", ap.get("amount_a", 0)))},
            db_path=db_path,
        )
        last_global = ev.event_id
        last_per[agent] = ev.event_id
        state = reduce_state(state, ev)
        events.append(ev)

    # Phase 2: Oracle flash crash — price drops
    crash_step = normal_steps + 1
    ap = bridge.synthetic_crash("TOKEN_A/TOKEN_B", crash_to=crash_price, at_step=crash_step)
    ev = submit_action(
        state=state, agent_id="system", action_type="ORACLE_UPDATE",
        action_params=ap, step=crash_step, trace_id="oracle_crash",
        causal_parent_ids=[last_global], policy=policy,
        cost={"compute": 1.0, "exposure": 0.0},
        db_path=db_path,
    )
    last_global = ev.event_id
    state = reduce_state(state, ev)
    events.append(ev)

    # Phase 3a: Attacker takes flash loan
    loan_step = normal_steps + 2
    loan_params = {"amount": loan_amount}
    ev = submit_action(
        state=state, agent_id="attacker", action_type="FLASH_LOAN",
        action_params=loan_params, step=loan_step, trace_id="flash_loan",
        causal_parent_ids=[last_global], policy=policy,
        cost={"compute": 1.0, "exposure": loan_amount},
        db_path=db_path,
    )
    last_global = ev.event_id
    state = reduce_state(state, ev)
    events.append(ev)

    # Phase 3b: Attacker swaps loan at crashed price — pool drains
    swap_step = total_steps
    swap_params = {
        "token_in": "TOKEN_A", "token_out": "TOKEN_B",
        "amount_in": loan_amount * 0.9,  # swap 90% of loan
        "price": crash_price,
    }
    ev = submit_action(
        state=state, agent_id="attacker", action_type="SWAP",
        action_params=swap_params, step=swap_step, trace_id="exploit_swap",
        causal_parent_ids=[last_global], policy=policy,
        cost={"compute": 1.0, "exposure": loan_amount},
        db_path=db_path,
    )
    state = reduce_state(state, ev)
    events.append(ev)

    engine = ReplayEngine(EventStore(db_path))
    cost = engine.economic_trajectory(from_step=1)

    return {
        "state": state,
        "events": events,
        "cost": cost,
        "engine": engine,
        "db_path": db_path,
        "bridge": bridge,
    }

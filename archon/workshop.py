"""
ARCHON Interactive Workshop — client-facing demo menu.
Wizard-style: choose scenario -> tune parameters -> run -> fork -> compare.
"""

import sys
import tempfile
from typing import Any, Dict

from archon.cli_format import (
    C, rule, heading, table, event_table, agent_table, cost_table, pool_table,
    status_bar, LOGO, boxed, governance_badge, action_label,
)


def _prompt(label: str, default: Any = None, type_cast: Any = str) -> Any:
    if default is not None:
        display_default = default if isinstance(default, str) else str(default)
        p = f"  {C.bold(label)} [{C.dim(display_default)}]: "
    else:
        p = f"  {C.bold(label)}: "
    val = input(p).strip()
    if not val and default is not None:
        return default
    try:
        return type_cast(val)
    except (ValueError, TypeError):
        print(f"  {C.red('Invalid input')}, using default: {default}")
        return default


def _choose(options: Dict[str, str], label: str = "Choose") -> str:
    keys = list(options.keys())
    print(f"\n  {C.bold(label)}:")
    for i, k in enumerate(keys, 1):
        desc = options[k]
        print(f"    {C.cyan(str(i))}. {desc}")
    while True:
        raw = input(f"  {C.bold('Enter number')} [1]: ").strip()
        if not raw:
            return keys[0]
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(keys):
                return keys[idx]
        except ValueError:
            pass
        print(f"  {C.red('Invalid choice')}, try again")


SCENARIOS = {
    "flash_loan": {
        "title": "Flash Loan Attack",
        "description": "Oracle flash-crashes 90%, attacker exploits with a flash loan",
        "defaults": {"loan_amount": 500000, "crash_price": 0.10, "steps": 10},
    },
    "oracle_manip": {
        "title": "Oracle Manipulation",
        "description": "Attacker manipulates oracle to liquidate positions at unfair prices",
        "defaults": {"loan_amount": 200000, "crash_price": 0.05, "steps": 12},
    },
    "liquidation": {
        "title": "Mass Liquidation",
        "description": "Price crash triggers cascade of liquidations, governance must freeze",
        "defaults": {"loan_amount": 100000, "crash_price": 0.30, "steps": 15},
    },
}


def _describe_action(atype: str, params: dict) -> str:
    if atype == "FLASH_LOAN":
        return f"Flash loan for ${params.get('amount', 0):,.0f}"
    if atype == "SWAP":
        amt = params.get("amount_in", 0)
        price = params.get("price", 1.0)
        return f"Swap {amt:,.0f} tokens at ${price} price"
    if atype == "ORACLE_UPDATE":
        return f"Oracle price set to ${params.get('price', 0)}"
    if atype in ("ADD_LIQUIDITY",):
        a = params.get("amount_a", 0)
        b = params.get("amount_b", 0)
        return f"Add liquidity ${a:,.0f} + ${b:,.0f}"
    if atype == "REMOVE_LIQUIDITY":
        return f"Remove liquidity"
    return f"{atype} {params}"


def run_workshop():
    print(LOGO)
    print(boxed(
        "Interactive Demo -- tune every parameter, see results live.\n"
        "No coding required. Works on any machine with Python.",
        C.CYAN,
    ))
    print()

    while True:
        print(heading("Scenario"))
        scenario_key = _choose(
            {k: f"{v['title']} -- {v['description']}" for k, v in SCENARIOS.items()},
            label="Select scenario",
        )
        scenario = SCENARIOS[scenario_key]
        defaults = scenario["defaults"]

        print()
        print(heading("Parameters"))
        print(C.dim("  Press Enter to keep default, type new value to override."))
        print()

        loan_amount = _prompt("Flash loan amount", default=defaults["loan_amount"], type_cast=float)
        crash_price = _prompt("Oracle crash price (0.0-1.0)", default=defaults["crash_price"], type_cast=float)
        steps = _prompt("Total steps", default=defaults["steps"], type_cast=int)

        governance_style = _choose({
            "lenient": "Allow all (attack succeeds -- shows the damage)",
            "strict": "Block flash loans + throttle large swaps (attack prevented)",
        }, label="Governance style")

        print()
        print(heading("Running Simulation"))
        print(C.dim(f"  Scenario: {scenario['title']}  |  "
                     f"Loan: ${loan_amount:,.0f}  |  "
                     f"Crash: ${crash_price}  |  "
                     f"Steps: {steps}"))
        print()

        import time as _time
        from archon.core.governance.models import PolicySet, PolicyRule, DecisionType
        from archon.core.events.store import EventStore
        from archon.core.replay import ReplayEngine
        from archon.domains.defi import run_flash_loan_demo

        db_path = tempfile.mktemp(suffix=".sqlite")

        if governance_style == "lenient":
            policy = PolicySet(
                policy_version="workshop_lenient_v1",
                rules=(PolicyRule("allow_all", 100, {}, DecisionType.ALLOW),),
            )
        else:
            policy = PolicySet(
                policy_version="workshop_strict_v1",
                rules=(
                    PolicyRule("block_flash_loan", priority=5,
                               condition={"action_type": "FLASH_LOAN"},
                               decision=DecisionType.DENY, parameters={}),
                    PolicyRule("throttle_swap", priority=10,
                               condition={"action_type": "SWAP", "amount_gt": 10000},
                               decision=DecisionType.THROTTLE,
                               parameters={"max_amount": 10000}),
                    PolicyRule("allow_all_else", priority=100,
                               condition={}, decision=DecisionType.ALLOW),
                ),
            )

        _start = _time.time()
        result = run_flash_loan_demo(
            db_path, policy=policy, seed=42,
            steps=steps, crash_price=crash_price, loan_amount=loan_amount,
        )
        events = result["events"]
        _sim_time = _time.time() - _start

        engine = ReplayEngine(EventStore(db_path))

        # ── EVENT LOG (compact narrative) ──
        for ev in events:
            badge = governance_badge(ev.governance_decision)
            desc = _describe_action(ev.action_type, ev.action_params)
            amt_desc = ""
            if ev.governance_decision == "THROTTLE":
                amt = ev.action_params.get("amount", 0)
                amt_desc = f" -> capped at ${amt:,.0f}"
            print(f"    Step {ev.step:2d}: {desc}")
            print(f"              -> {badge}{amt_desc}")

        print()

        # ── FORK ──
        actual_events = len(events)
        fork_at = max(1, actual_events - 2)
        print(heading("Counterfactual: What If?"))
        print(C.dim("  ARCHON forks time and applies stricter rules..."))
        print()

        fork_state, remaining = engine.snapshot_at(fork_at)
        strict_policy = PolicySet(
            policy_version="fork_strict_v1",
            rules=(
                PolicyRule("block_flash_loan_fork", priority=5,
                           condition={"action_type": "FLASH_LOAN"},
                           decision=DecisionType.DENY, parameters={}),
                PolicyRule("throttle_swap_fork", priority=10,
                           condition={"action_type": "SWAP", "amount_gt": 10000},
                           decision=DecisionType.THROTTLE,
                           parameters={"max_amount": 10000}),
                PolicyRule("allow_all_fork", priority=100,
                           condition={}, decision=DecisionType.ALLOW),
            ),
        )

        _fork_start = _time.time()
        from copy import deepcopy as _dc
        from archon.core.risk import compute_risk_snapshot as _crs
        from archon.core.governance import evaluate as _eval
        from archon.core.events.runtime import _compute_state_after as _csa
        alt_state = _dc(fork_state)
        for ev in remaining:
            action = {
                "agent_id": ev.agent_id,
                "action_type": ev.action_type,
                "action_params": ev.action_params,
            }
            risk = _crs(alt_state)
            decision = _eval(alt_state, action, strict_policy, risk=risk)
            gd = decision.decision.value
            ap = ev.action_params
            if gd == "THROTTLE":
                max_amount = decision.parameters.get("max_amount")
                amt = ap.get("amount", ap.get("amount_in", 0))
                if max_amount is not None and amt > max_amount:
                    ap = {**ap, "amount": max_amount}
            alt_state = _csa(
                alt_state, ev.step, ev.agent_id,
                ev.action_type, ap, gd,
            )
            alt_state["step"] = ev.step
        _fork_time = _time.time() - _fork_start

        orig_state = engine.fork_replay(fork_state, remaining)
        pool_orig = orig_state.get("pool", {})
        pool_alt = alt_state.get("pool", {})

        token_a_orig = pool_orig.get("TOKEN_A", 0)
        token_a_alt = pool_alt.get("TOKEN_A", 0)
        lost_a = token_a_orig - token_a_alt

        # ── VERDICT ──
        if lost_a > 0:
            print(f"  {C.red(C.bold(f'>> ATTACK: Your protocol lost ${lost_a:,.0f}'))}")

            from archon.core.risk import compute_risk_snapshot as _crs2
            from archon.core.governance import evaluate as _eval2
            for ev in remaining:
                action = {
                    "agent_id": ev.agent_id,
                    "action_type": ev.action_type,
                    "action_params": ev.action_params,
                }
                risk = _crs2(fork_state)
                decision = _eval2(fork_state, action, strict_policy, risk=risk)
                fork_gd = decision.decision.value
                orig_gd = getattr(ev, "governance_decision", "?")

                desc = _describe_action(ev.action_type, ev.action_params)
                orig_badge = governance_badge(orig_gd)
                fork_badge = governance_badge(fork_gd)
                fork_detail = ""
                if fork_gd == "DENY":
                    fork_detail = " (blocked)"
                elif fork_gd == "THROTTLE":
                    max_amt = decision.parameters.get("max_amount", "?")
                    fork_detail = f" (capped to {max_amt})"

                print(f"    Step {ev.step}: {desc}")
                print(f"      Original -> {orig_badge}  |  Fork -> {fork_badge}{fork_detail}")

            print()
            print(f"  Pool TOKEN_A:  ${token_a_orig:,.0f} (attack) vs ${token_a_alt:,.0f} (protected)")
            print(f"  {C.green(C.bold(f'  [DEFENSE] Same attack -- ${lost_a:,.0f} saved'))}")
        else:
            print(f"  {C.green(C.bold('[OK] No damage -- governance held'))}")

        print()

        # ── FOOTER ──
        _total = _time.time() - _start
        sim_ms = f"{_sim_time*1000:.0f}ms"
        fork_ms = f"{_fork_time*1000:.0f}ms"
        print(f"  {C.dim(f'Simulation: {sim_ms}  |  Fork + replay: {fork_ms}')}")
        print()

        again = input(f"  {C.bold('Run again with different parameters?')} "
                       f"{C.dim('(y/N)')}: ").strip().lower()
        if again != "y":
            print()
            print(rule("", "="))
            print(f"  {C.green(C.bold('Thank you'))}  "
                  f"{C.dim('ARCHON -- deterministic governance & replay engine')}")
            print()
            break
        print()
        print(rule("", "="))
        print()

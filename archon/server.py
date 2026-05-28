"""
ARCHON Web Server — modern web interface for deterministic governance simulation.
"""

import json
import os
import tempfile
import time
from copy import deepcopy
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, FileResponse, PlainTextResponse
from pydantic import BaseModel

from archon.core.events.store import EventStore
from archon.core.replay import ReplayEngine
from archon.core.governance.models import PolicySet, PolicyRule, DecisionType
from archon.core.governance import evaluate
from archon.core.risk import compute_risk_snapshot
from archon.core.events.runtime import _compute_state_after
from archon.domains.defi import run_flash_loan_demo

app = FastAPI(title="ARCHON")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# ── Governance presets for fork comparison ──

FORK_POLICIES: Dict[str, Dict] = {
    "block_flash_loans": {
        "label": "Block flash loans",
        "rules": [
            {"name": "Deny flash loans", "action": "FLASH_LOAN", "decision": "DENY"},
        ],
    },
    "throttle_swaps": {
        "label": "Throttle large swaps",
        "rules": [
            {"name": "Cap swaps > 10K", "action": "SWAP", "decision": "THROTTLE", "threshold": 10000, "max": 10000},
        ],
    },
    "strict": {
        "label": "Block flash loans + throttle swaps",
        "rules": [
            {"name": "Deny flash loans", "action": "FLASH_LOAN", "decision": "DENY"},
            {"name": "Cap swaps > 10K", "action": "SWAP", "decision": "THROTTLE", "threshold": 10000, "max": 10000},
        ],
    },
    "max_flash_loan": {
        "label": "Cap flash loans at $100K",
        "rules": [
            {"name": "Cap flash loans > $100K", "action": "FLASH_LOAN", "decision": "THROTTLE", "threshold": 100000, "max": 100000},
        ],
    },
}


def _build_fork_policy(mode: str) -> PolicySet:
    preset = FORK_POLICIES.get(mode, FORK_POLICIES["strict"])
    rules = []
    for i, r in enumerate(preset["rules"]):
        if r["decision"] == "DENY":
            rules.append(PolicyRule(f"fork_rule_{i}", priority=5 + i,
                         condition={"action_type": r["action"]},
                         decision=DecisionType.DENY, parameters={}))
        elif r["decision"] == "THROTTLE":
            threshold = r.get("threshold", r.get("max", 0))
            rules.append(PolicyRule(f"fork_rule_{i}", priority=5 + i,
                         condition={"action_type": r["action"], "amount_gt": threshold},
                         decision=DecisionType.THROTTLE,
                         parameters={"max_amount": r["max"]}))
    rules.append(PolicyRule("allow_all_else", priority=100,
                 condition={}, decision=DecisionType.ALLOW))
    return PolicySet(policy_version=f"fork_{mode}_v1", rules=tuple(rules))


class SimulateRequest(BaseModel):
    loan_amount: float = 500000.0
    crash_price: float = 0.10
    steps: int = 10
    fork_governance: str = "strict"


class SimulateResponse(BaseModel):
    events: list
    sim_time_ms: float
    damage: float
    total_pool_before: float
    total_pool_orig: float
    total_pool_alt: float
    pool_before: dict
    pool_orig: dict
    pool_alt: dict
    token_a_before: float
    token_a_orig: float
    token_a_alt: float
    token_b_before: float
    token_b_orig: float
    token_b_alt: float
    pool_pct_lost: float
    agents_orig: dict
    agents_alt: dict
    fork_decisions: list
    fork_rules: list
    governance_mode: str
    governance_label: str


@app.get("/", response_class=HTMLResponse)
async def index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path, media_type="text/html")
    return HTMLResponse("<h1>ARCHON</h1><p>Static UI not found.</p>")


@app.post("/api/simulate", response_model=SimulateResponse)
def simulate(req: SimulateRequest):
    db_path = tempfile.mktemp(suffix=".sqlite")
    seed = 42

    # Simulation always runs with allow-all so attack happens
    sim_policy = PolicySet(
        policy_version="sim_v1",
        rules=(PolicyRule("allow_all", 100, {}, DecisionType.ALLOW),),
    )

    _start = time.time()
    result = run_flash_loan_demo(
        db_path, policy=sim_policy, seed=seed,
        steps=req.steps, crash_price=req.crash_price,
        loan_amount=req.loan_amount,
    )
    events_data = result["events"]
    _sim_time = (time.time() - _start) * 1000

    engine = ReplayEngine(EventStore(db_path))
    fork_at = max(1, len(events_data) - 3)

    # Build fork policy from selected governance mode
    preset = FORK_POLICIES.get(req.fork_governance, FORK_POLICIES["strict"])
    fork_policy = _build_fork_policy(req.fork_governance)

    fork_state, remaining = engine.snapshot_at(fork_at)
    pool_before = fork_state.get("pool", {})
    alt_state = deepcopy(fork_state)
    fork_decisions = []

    for ev in remaining:
        action = {
            "agent_id": ev.agent_id,
            "action_type": ev.action_type,
            "action_params": ev.action_params,
        }
        risk = compute_risk_snapshot(alt_state)
        decision = evaluate(alt_state, action, fork_policy, risk=risk)
        gd = decision.decision.value
        ap = ev.action_params
        if gd == "THROTTLE":
            max_amount = decision.parameters.get("max_amount")
            amt = ap.get("amount", ap.get("amount_in", 0))
            if max_amount is not None and amt > max_amount:
                ap = {**ap, "amount": max_amount}
        alt_state = _compute_state_after(alt_state, ev.step, ev.agent_id,
                                         ev.action_type, ap, gd)
        alt_state["step"] = ev.step
        fork_decisions.append({
            "step": ev.step,
            "action": ev.action_type,
            "params": ev.action_params,
            "orig_gd": getattr(ev, "governance_decision", "?"),
            "fork_gd": gd,
        })

    orig_state = engine.fork_replay(fork_state, remaining)
    pool_orig = orig_state.get("pool", {})
    pool_alt = alt_state.get("pool", {})

    token_a_before = pool_before.get("TOKEN_A", 1000000)
    token_b_before = pool_before.get("TOKEN_B", 1000000)
    token_a_orig = pool_orig.get("TOKEN_A", 0)
    token_a_alt = pool_alt.get("TOKEN_A", 0)
    token_b_orig = pool_orig.get("TOKEN_B", 0)
    token_b_alt = pool_alt.get("TOKEN_B", 0)

    total_before = token_a_before + token_b_before
    total_orig = token_a_orig + token_b_orig
    total_alt = token_a_alt + token_b_alt
    damage = token_a_orig - token_a_alt
    pool_pct_lost = round((damage / total_before) * 100, 1) if total_before else 0

    events_serialized = []
    for ev in events_data:
        events_serialized.append({
            "step": ev.step,
            "agent": ev.agent_id,
            "action": ev.action_type,
            "params": ev.action_params,
            "gd": ev.governance_decision,
        })

    agents_orig_data = {}
    for aid, ag in (orig_state.get("agents") or {}).items():
        agents_orig_data[aid] = {"tokens": ag.get("tokens", {}), "balance": ag.get("balance", 0)}
    agents_alt_data = {}
    for aid, ag in (alt_state.get("agents") or {}).items():
        agents_alt_data[aid] = {"tokens": ag.get("tokens", {}), "balance": ag.get("balance", 0)}

    return SimulateResponse(
        events=events_serialized,
        sim_time_ms=round(_sim_time, 1),
        damage=max(0, damage),
        total_pool_before=total_before,
        total_pool_orig=total_orig,
        total_pool_alt=total_alt,
        pool_before=dict(pool_before),
        pool_orig=dict(pool_orig),
        pool_alt=dict(pool_alt),
        token_a_before=token_a_before,
        token_a_orig=token_a_orig,
        token_a_alt=token_a_alt,
        token_b_before=token_b_before,
        token_b_orig=token_b_orig,
        token_b_alt=token_b_alt,
        pool_pct_lost=pool_pct_lost,
        agents_orig=agents_orig_data,
        agents_alt=agents_alt_data,
        fork_decisions=fork_decisions,
        fork_rules=preset["rules"],
        governance_mode=req.fork_governance,
        governance_label=preset["label"],
    )


@app.post("/api/report")
def report(req: SimulateRequest):
    """Run simulation and return markdown report."""
    db_path = tempfile.mktemp(suffix=".sqlite")
    seed = 42

    sim_policy = PolicySet(
        policy_version="sim_v1",
        rules=(PolicyRule("allow_all", 100, {}, DecisionType.ALLOW),),
    )

    result = run_flash_loan_demo(
        db_path, policy=sim_policy, seed=seed,
        steps=req.steps, crash_price=req.crash_price,
        loan_amount=req.loan_amount,
    )
    events_data = result["events"]

    engine = ReplayEngine(EventStore(db_path))
    fork_at = max(1, len(events_data) - 3)
    preset = FORK_POLICIES.get(req.fork_governance, FORK_POLICIES["strict"])
    fork_policy = _build_fork_policy(req.fork_governance)

    fork_state, remaining = engine.snapshot_at(fork_at)
    pool_before = fork_state.get("pool", {})
    alt_state = deepcopy(fork_state)
    fork_decisions = []

    for ev in remaining:
        action = {
            "agent_id": ev.agent_id,
            "action_type": ev.action_type,
            "action_params": ev.action_params,
        }
        risk = compute_risk_snapshot(alt_state)
        decision = evaluate(alt_state, action, fork_policy, risk=risk)
        gd = decision.decision.value
        ap = ev.action_params
        if gd == "THROTTLE":
            max_amount = decision.parameters.get("max_amount")
            amt = ap.get("amount", ap.get("amount_in", 0))
            if max_amount is not None and amt > max_amount:
                ap = {**ap, "amount": max_amount}
        alt_state = _compute_state_after(alt_state, ev.step, ev.agent_id,
                                         ev.action_type, ap, gd)
        alt_state["step"] = ev.step
        fork_decisions.append({
            "step": ev.step,
            "action": ev.action_type,
            "params": ev.action_params,
            "orig_gd": getattr(ev, "governance_decision", "?"),
            "fork_gd": gd,
        })

    orig_state = engine.fork_replay(fork_state, remaining)
    pool_orig = orig_state.get("pool", {})
    pool_alt = alt_state.get("pool", {})

    token_a_before = pool_before.get("TOKEN_A", 1000000)
    token_b_before = pool_before.get("TOKEN_B", 1000000)
    token_a_orig = pool_orig.get("TOKEN_A", 0)
    token_a_alt = pool_alt.get("TOKEN_A", 0)
    token_b_orig = pool_orig.get("TOKEN_B", 0)
    token_b_alt = pool_alt.get("TOKEN_B", 0)
    damage = max(0, token_a_orig - token_a_alt)

    lines = [
        "# ARCHON Simulation Report",
        "",
        f"**Governance mode:** {preset['label']}",
        f"**Loan amount:** ${req.loan_amount:,.0f}",
        f"**Crash price:** ${req.crash_price:.2f}",
        f"**Steps:** {req.steps}",
        "",
        "## Attack Timeline",
        "",
    ]
    for ev in events_data:
        p = ev.action_params
        if ev.action_type == "FLASH_LOAN":
            lines.append(f"- Step {ev.step}: Flash loan ${p.get('amount',0):,.0f} \u2192 {ev.governance_decision}")
        elif ev.action_type == "SWAP":
            lines.append(f"- Step {ev.step}: Swap {p.get('amount_in',0):,.0f} tokens at ${p.get('price',0)} \u2192 {ev.governance_decision}")
        elif ev.action_type == "ORACLE_UPDATE":
            lines.append(f"- Step {ev.step}: Oracle set to ${p.get('price',0)} \u2192 {ev.governance_decision}")
        elif ev.action_type == "ADD_LIQUIDITY":
            lines.append(f"- Step {ev.step}: Add liquidity \u2192 {ev.governance_decision}")
        else:
            lines.append(f"- Step {ev.step}: {ev.action_type} \u2192 {ev.governance_decision}")

    lines += [
        "",
        "## Fork Timeline",
        "",
    ]
    for fd in fork_decisions:
        lines.append(f"- Step {fd['step']}: {fd['action']} | Original: {fd['orig_gd']} \u2192 Fork: {fd['fork_gd']}")

    lines += [
        "",
        "## Pool Impact",
        "",
        f"| Token | Before Fork | Attack Timeline | Fork Timeline |",
        f"|-------|-------------|-----------------|---------------|",
        f"| TOKEN_A | ${token_a_before:,.0f} | ${token_a_orig:,.0f} | ${token_a_alt:,.0f} |",
        f"| TOKEN_B | ${token_b_before:,.0f} | ${token_b_orig:,.0f} | ${token_b_alt:,.0f} |",
        "",
    ]
    if damage > 0:
        lines.append(f"**Damage prevented:** ${damage:,.0f} would have been drained from TOKEN_A pool.")
        lines.append(f"**Governance rules applied:** {preset['label']}.")
    else:
        lines.append("**No damage.** Governance rules held.")

    return PlainTextResponse("\n".join(lines), media_type="text/markdown")


@app.get("/api/presets")
def presets():
    return {
        mode: {"label": info["label"], "rules": info["rules"]}
        for mode, info in FORK_POLICIES.items()
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)

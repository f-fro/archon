"""
Risk Engine — pure function for deterministic risk computation.

Contract:
    compute_risk_snapshot(state) -> RiskSnapshot
        - pure function: no side effects, no DB, no RNG, no clocks
        - same state → identical RiskSnapshot
        - all metrics are computed from agent balances and statuses only
"""

from typing import Dict

from archon.core.replay.state_reducer import StateSnapshot
from archon.core.risk.models import RiskSnapshot


def compute_risk_snapshot(state: StateSnapshot) -> RiskSnapshot:
    """
    Compute a deterministic RiskSnapshot from the current state.

    Metrics computed:
        - total_supply: sum of all agent balances
        - agent_count: number of known agents
        - frozen_ratio: fraction of agents with status FROZEN
        - balance_concentration: normalized Herfindahl-Hirschman Index
        - agent_risk_scores: per-agent risk (balance share + frozen penalty)
        - ssi: weighted composite of frozen_ratio and balance_concentration
    """
    step = state.get("step", 0)
    agents = state.get("agents", {})

    total_supply = 0.0
    agent_count = len(agents)
    frozen_count = 0

    for aid, agent in agents.items():
        balance = agent.get("balance", 0.0)
        total_supply += balance
        if agent.get("status") == "FROZEN":
            frozen_count += 1

    frozen_ratio = frozen_count / agent_count if agent_count > 0 else 0.0

    balance_concentration = _compute_concentration(agents, total_supply) if agent_count > 0 and total_supply > 0 else 0.0

    ssi = _compute_ssi(frozen_ratio, balance_concentration)

    agent_risk_scores = _compute_agent_risk_scores(agents, total_supply, agent_count)

    return RiskSnapshot(
        step=step,
        ssi=ssi,
        agent_risk_scores=agent_risk_scores,
        frozen_ratio=frozen_ratio,
        balance_concentration=balance_concentration,
        total_supply=total_supply,
        agent_count=agent_count,
    )


def _compute_concentration(agents: Dict, total_supply: float) -> float:
    """
    Compute normalized Herfindahl-Hirschman Index (HHI).

    HHI = sum((balance_i / total_supply)^2)
    Normalized HHI = (HHI - 1/N) / (1 - 1/N)

    Returns 0.0 for equal distribution, 1.0 for monopoly.
    """
    n = len(agents)
    if n <= 1:
        return 1.0

    hhi = 0.0
    for agent in agents.values():
        share = agent.get("balance", 0.0) / total_supply
        hhi += share * share

    min_hhi = 1.0 / n
    if hhi <= min_hhi:
        return 0.0

    return (hhi - min_hhi) / (1.0 - min_hhi)


def _compute_ssi(frozen_ratio: float, concentration: float) -> float:
    """
    Systemic Stress Index — weighted composite of risk factors.

    SSI = 0.4 * frozen_ratio + 0.6 * concentration

    Weights are configurable in future versions.
    """
    return (0.4 * frozen_ratio) + (0.6 * concentration)


def _compute_agent_risk_scores(agents: Dict, total_supply: float, agent_count: int) -> Dict[str, float]:
    """
    Compute per-agent risk scores (0.0 = safe, 1.0 = critical).

    Factors:
        - Balance share (higher → riskier, too-big-to-fail)
        - Status penalty (+0.3 if FROZEN)
    """
    scores: Dict[str, float] = {}
    avg_balance = total_supply / agent_count if agent_count > 0 else 0.0

    for aid, agent in agents.items():
        balance = agent.get("balance", 0.0)
        status = agent.get("status", "ACTIVE")

        balance_risk = min(balance / (avg_balance * 2) if avg_balance > 0 else 0.0, 1.0)
        frozen_penalty = 0.3 if status == "FROZEN" else 0.0

        score = min(balance_risk + frozen_penalty, 1.0)
        scores[aid] = round(score, 4)

    return scores

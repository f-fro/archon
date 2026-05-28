"""
Risk model — immutable snapshot of systemic and agent-level risk metrics.

All metrics are deterministic functions of the state.
"""

from typing import Dict

from pydantic import BaseModel, Field

from archon.determinism import stable_hash


class RiskSnapshot(BaseModel):
    """
    Immutable snapshot of risk metrics at a given step.

    Computed deterministically from the state — same state always
    produces identical RiskSnapshot.
    """
    step: int
    ssi: float = Field(ge=0.0, le=1.0, description="Systemic Stress Index (0 = stable, 1 = critical)")
    agent_risk_scores: Dict[str, float] = Field(default_factory=dict)
    frozen_ratio: float = Field(ge=0.0, le=1.0)
    balance_concentration: float = Field(ge=0.0, le=1.0)
    total_supply: float = Field(ge=0.0)
    agent_count: int = Field(ge=0)

    @property
    def snapshot_id(self) -> str:
        """Deterministic hash of the risk snapshot for event referencing."""
        return stable_hash({
            "step": self.step,
            "ssi": self.ssi,
            "frozen_ratio": self.frozen_ratio,
            "balance_concentration": self.balance_concentration,
            "total_supply": self.total_supply,
            "agent_count": self.agent_count,
        })

    model_config = {
        'frozen': True,
    }

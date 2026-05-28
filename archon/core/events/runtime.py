"""
Experiment Runtime — orchestrator that connects governance, state reduction, and event storage.

Provides:
    submit_action() — the canonical path: propose → evaluate → reduce → append
"""

from typing import Any, Dict, List, Optional

from archon.core.events.store import append_event, EventStore
from archon.core.governance import evaluate, DecisionType, GovernanceDecision, PolicySet
from archon.determinism import stable_hash
from archon.core.replay.state_reducer import StateSnapshot, reduce_state
from archon.core.risk import compute_risk_snapshot, RiskSnapshot


def submit_action(
    state: StateSnapshot,
    agent_id: str,
    action_type: str,
    action_params: Dict[str, Any],
    step: int,
    trace_id: str,
    causal_parent_ids: List[str],
    policy: PolicySet,
    agent_reasoning: Optional[str] = None,
    cost: Optional[Dict[str, float]] = None,
    db_path: str = "archon_events.sqlite",
    experiment_id: Optional[str] = None,
) -> Any:
    """
    Submit an action through the full governance pipeline.

    Pipeline:
        1. Compute RiskSnapshot from current state
        2. Evaluate action against policy with risk snapshot (evaluate)
        3. If THROTTLE, reduce action_params per decision parameters
        4. Compute state_after by applying the (possibly reduced) action
        5. Append event to the event store

    Args:
        state: Current StateSnapshot before the action.
        agent_id: Agent proposing the action.
        action_type: Type of action (TRANSFER, MINT, FREEZE_AGENT, etc.).
        action_params: Parameters for the action.
        step: Global step number.
        trace_id: Trace identifier for causal tracking.
        causal_parent_ids: List of parent event IDs.
        policy: PolicySet to evaluate against.
        agent_reasoning: Agent's chain-of-thought (XAI audit trail).
        cost: Economic cost breakdown (compute, latency, exposure, etc.).
        db_path: Path to the SQLite database.
        experiment_id: Optional experiment manifest ID (I10).

    Returns:
        The created and stored SystemicEvent.

    Raises:
        InvalidTransition: If the action cannot be applied.
        ValueError: If THROTTLE is applied to an action without amount.
    """
    # Validate causal graph integrity before processing
    from archon.core.causality import CausalGraph
    store = EventStore(db_path)
    graph = CausalGraph.build(store)
    graph.validate(f"evt_pending_{step}_{agent_id}", causal_parent_ids, step, store)

    action = {
        "agent_id": agent_id,
        "action_type": action_type,
        "action_params": action_params,
    }

    risk = compute_risk_snapshot(state)
    decision = evaluate(state, action, policy, risk=risk)

    if decision.decision == DecisionType.THROTTLE:
        if "amount" not in action_params and "amount_in" not in action_params:
            raise ValueError(
                f"THROTTLE decision for {action_type} requires 'amount' or 'amount_in' in action_params"
            )
        max_amount = decision.parameters.get("max_amount")
        amount = action_params.get("amount", action_params.get("amount_in", 0))
        if max_amount is not None and amount > max_amount:
            action_params = {**action_params, "amount": max_amount}

    state_after = _compute_state_after(state, step, agent_id, action_type, action_params, decision.decision.value)

    gov_dict = decision.to_event_dict()

    proposed_action = {
        "agent_id": agent_id,
        "action_type": action_type,
        "action_params": action_params,
        "step": step,
        "trace_id": trace_id,
        "causal_parent_ids": causal_parent_ids,
        "agent_reasoning": agent_reasoning,
        "cost": cost or {},
    }

    return append_event(
        proposed_action=proposed_action,
        governance_decision=gov_dict,
        state_before=state,
        state_after=state_after,
        db_path=db_path,
        experiment_id=experiment_id,
    )


def _compute_state_after(
    state: StateSnapshot,
    step: int,
    agent_id: str,
    action_type: str,
    action_params: Dict[str, Any],
    governance_decision: str,
) -> StateSnapshot:
    """
    Compute the state after applying an action using the canonical reduce_state path.
    Uses verify_hash=False because the event has a placeholder hash — the real hash
    is computed by append_event after this function returns.
    """
    from archon.core.events.models import SystemicEvent
    from datetime import datetime, timezone

    mock_event = SystemicEvent(
        event_id="submit_action_temp",
        event_version="1.0",
        timestamp=datetime.fromtimestamp(step, tz=timezone.utc),
        step=step,
        trace_id="",
        causal_parent_ids=["_ROOT_"],
        agent_id=agent_id,
        action_type=action_type,
        action_params=action_params,
        governance_decision=governance_decision,
        policy_version="",
        policy_hash="sha256:" + "0" * 64,
        reason="",
        latency_ms=0,
        risk_snapshot_ref=None,
        state_before_hash=stable_hash(state),
        state_after_hash="sha256:" + "0" * 64,
    )

    return reduce_state(state, mock_event, verify_hash=False)

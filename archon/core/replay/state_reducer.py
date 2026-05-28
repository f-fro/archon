"""
State Reducer — pure function for deterministic state transitions.
Applies a single SystemicEvent to a StateSnapshot and returns the new state.

Contract:
    f(previous_state: StateSnapshot, event: SystemicEvent) -> StateSnapshot

Guarantees:
    - Pure function: no side effects, no DB, no RNG, no clocks, no globals
    - Immutable: previous_state remains byte-identical
    - Self-verifying: asserts recomputed hash matches event.state_after_hash
"""

from copy import deepcopy
from typing import Any, Dict

from archon.determinism import stable_hash
from archon.core.events.models import SystemicEvent
from archon.core.replay.exceptions import InvalidTransition


# Type alias for the state snapshot
StateSnapshot = Dict[str, Any]


def _genesis_state() -> StateSnapshot:
    """Create the initial empty state for step 0."""
    return {
        "step": 0,
        "agents": {},
        "system": {
            "event_count": 0,
        },
    }


def _apply_transfer(state: StateSnapshot, event: SystemicEvent) -> StateSnapshot:
    """Apply a TRANSFER action: move balance from sender to target."""
    agent_id = event.agent_id
    target = event.action_params.get("target")
    amount = event.action_params.get("amount")

    if not isinstance(target, str) or not target:
        raise InvalidTransition(event.step, event.event_id,
                                "TRANSFER requires string 'target' in action_params")
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise InvalidTransition(event.step, event.event_id,
                                "TRANSFER requires positive 'amount' in action_params")

    state = deepcopy(state)

    # Ensure both agents exist
    for aid in (agent_id, target):
        if aid not in state["agents"]:
            state["agents"][aid] = {"balance": 0.0, "status": "ACTIVE"}

    # Check sender status
    if state["agents"][agent_id].get("status") == "FROZEN":
        raise InvalidTransition(event.step, event.event_id,
                                f"Agent {agent_id} is FROZEN, cannot transfer")

    # Check sufficient balance
    if state["agents"][agent_id]["balance"] < amount:
        raise InvalidTransition(event.step, event.event_id,
                                f"Insufficient balance: {state['agents'][agent_id]['balance']} < {amount}")

    state["agents"] = dict(state["agents"])
    state["agents"][agent_id] = dict(state["agents"][agent_id])
    state["agents"][agent_id]["balance"] = state["agents"][agent_id]["balance"] - amount

    state["agents"][target] = dict(state["agents"][target])
    state["agents"][target]["balance"] = state["agents"][target]["balance"] + amount

    return state


def _apply_mint(state: StateSnapshot, event: SystemicEvent) -> StateSnapshot:
    """Apply a MINT action: create new balance for an agent."""
    agent_id = event.agent_id
    amount = event.action_params.get("amount")

    if not isinstance(amount, (int, float)) or amount <= 0:
        raise InvalidTransition(event.step, event.event_id,
                                "MINT requires positive 'amount' in action_params")

    state = deepcopy(state)

    if agent_id not in state["agents"]:
        state["agents"][agent_id] = {"balance": 0.0, "status": "ACTIVE"}

    state["agents"] = dict(state["agents"])
    state["agents"][agent_id] = dict(state["agents"][agent_id])
    state["agents"][agent_id]["balance"] = state["agents"][agent_id]["balance"] + amount

    return state


def _apply_freeze_agent(state: StateSnapshot, event: SystemicEvent) -> StateSnapshot:
    """Apply a FREEZE_AGENT action: set agent status to FROZEN."""
    agent_id = event.agent_id

    state = deepcopy(state)

    if agent_id not in state["agents"]:
        raise InvalidTransition(event.step, event.event_id,
                                f"Cannot freeze unknown agent {agent_id}")

    state["agents"] = dict(state["agents"])
    state["agents"][agent_id] = dict(state["agents"][agent_id])
    state["agents"][agent_id]["status"] = "FROZEN"

    return state


_NOOP_DECISIONS = frozenset({"DENY", "FREEZE"})

# Public dispatcher for use by submit_action() and other orchestrators
ACTION_DISPATCH = {
    "TRANSFER": _apply_transfer,
    "MINT": _apply_mint,
    "FREEZE_AGENT": _apply_freeze_agent,
}

_ACTION_DISPATCH = ACTION_DISPATCH


def apply_noop(state: StateSnapshot, event: SystemicEvent) -> StateSnapshot:
    """
    Apply a no-op (governance DENY/FREEZE).
    Semantic state unchanged, but metadata advances.
    """
    new_state = deepcopy(state)
    new_state = dict(new_state)
    new_state["step"] = event.step
    new_state["system"] = dict(new_state["system"])
    new_state["system"]["event_count"] = new_state["system"]["event_count"] + 1
    return new_state


def reduce_state(previous_state: StateSnapshot, event: SystemicEvent,
                 verify_hash: bool = True) -> StateSnapshot:
    """
    Apply a single SystemicEvent to a StateSnapshot, returning a new StateSnapshot.

    Args:
        previous_state: The immutable state before the event.
        event: The SystemicEvent to apply.

    Returns:
        A new StateSnapshot after applying the event.

    Raises:
        InvalidTransition: If the event cannot be applied (e.g., bad params, frozen agent).
        ReplayHashMismatch: If the computed state hash does not match event.state_after_hash.
    """
    # Protect against accidental mutation of the input
    before_hash = stable_hash(previous_state)

    # If governance denied or froze the action, no semantic state change
    if event.governance_decision in _NOOP_DECISIONS:
        if event.action_type == "GENESIS":
            raise InvalidTransition(
                event.step, event.event_id,
                f"GENESIS event cannot be DENY/FREEZE"
            )
        new_state = apply_noop(previous_state, event)
    else:
        if event.governance_decision == "THROTTLE" and "amount" not in event.action_params and "amount_in" not in event.action_params:
            raise InvalidTransition(
                event.step, event.event_id,
                f"THROTTLE decision requires 'amount' in action_params, got {event.action_params}"
            )
        action_type = event.action_type
        handler = _ACTION_DISPATCH.get(action_type)
        if handler is None:
            raise InvalidTransition(
                event.step, event.event_id,
                f"Unknown action_type: {action_type}"
            )
        new_state = handler(previous_state, event)

        # Update system metadata
        new_state = dict(new_state)
        new_state["step"] = event.step
        new_state["system"] = dict(new_state["system"])
        new_state["system"]["event_count"] = new_state["system"]["event_count"] + 1

    # Self-verify: recompute hash and compare to stored hash
    if verify_hash:
        recomputed_hash = stable_hash(new_state)
        if recomputed_hash != event.state_after_hash:
            from archon.core.replay.exceptions import ReplayHashMismatch
            raise ReplayHashMismatch(
                step=event.step,
                event_id=event.event_id,
                expected=event.state_after_hash,
                actual=recomputed_hash,
            )

    # Verify immutability contract
    assert stable_hash(previous_state) == before_hash, \
        "previous_state was mutated (contract violation)"

    return new_state

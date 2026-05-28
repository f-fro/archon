"""
Prompt templates for LLM agents in Archon simulations.

Contract:
    build_system_prompt(...) -> str
        - deterministic: no RNG, no wall-clock time
        - includes available actions, current state, and policy constraints
"""

from typing import Any, Dict, List, Optional

from archon.core.replay.state_reducer import StateSnapshot
from archon.core.governance.models import PolicySet


def build_system_prompt(
    domain: str = "decentralized finance",
    allowed_actions: Optional[List[str]] = None,
) -> str:
    """
    Build the system prompt that defines the agent's role and constraints.
    """
    if allowed_actions is None:
        allowed_actions = ["TRANSFER", "MINT", "FREEZE_AGENT"]

    return (
        f"You are an autonomous agent operating in a {domain} simulation.\n"
        f"\n"
        f"AVAILABLE ACTIONS:\n"
        + "\n".join(f"  - {a}" for a in allowed_actions) + "\n"
        f"\n"
        f"RULES:\n"
        f"  1. All actions are subject to governance policy — violations will be blocked.\n"
        f"  2. You MUST respond with valid JSON only (no markdown, no explanation outside JSON).\n"
        f"  3. Include your reasoning so the decision can be audited (XAI).\n"
        f"\n"
        f"RESPONSE FORMAT:\n"
        f'{{"agent_id": "...", "action_type": "...", "action_params": {{...}}, "reasoning": "..."}}\n'
    )


def build_action_prompt(
    agent_id: str,
    state: StateSnapshot,
    policy: PolicySet,
    objective: str = "maximize your balance",
) -> str:
    """
    Build the action prompt for a specific agent at a specific state.

    Args:
        agent_id: The agent making the decision.
        state: Current StateSnapshot.
        policy: Active PolicySet.
        objective: Agent's objective function.

    Returns:
        Prompt string for the LLM.
    """
    agent = state.get("agents", {}).get(agent_id, {})
    balance = agent.get("balance", 0.0)
    status = agent.get("status", "ACTIVE")
    step = state.get("step", 0)

    policy_rules = []
    for rule in policy.rules:
        policy_rules.append(
            f"  - if {rule.condition} → {rule.decision.value}"
            + (f" (params: {rule.parameters})" if rule.parameters else "")
        )

    return (
        f"\n=== CURRENT STEP: {step} ===\n"
        f"\n"
        f"AGENT: {agent_id}\n"
        f"  Balance: {balance}\n"
        f"  Status: {status}\n"
        f"  Objective: {objective}\n"
        f"\n"
        f"ACTIVE POLICY ({policy.policy_version}):\n"
        + "\n".join(policy_rules) + "\n"
        f"\n"
        f"What action do you take? Respond with JSON only.\n"
    )

"""
Agent reasoning loop — orchestrates LLM-driven action proposal through governance.

Flow per step:
    1. Pick an agent (deterministic round-robin from seed)
    2. Build system + action prompts from current state and policy
    3. Call LLM provider with tool definitions
    4. Parse tool call into action_type / action_params / reasoning
    5. Submit action through governance pipeline (submit_action)
    6. Return the created SystemicEvent
"""

from typing import Any, Dict, List, Optional

from archon.core.events.runtime import submit_action
from archon.core.governance.models import PolicySet
from archon.core.replay.state_reducer import StateSnapshot
from archon.llm.adapter import VALID_ACTION_TYPES
from archon.llm.prompts import build_system_prompt, build_action_prompt
from archon.llm.provider import LLMProvider, ToolDefinition


class LlmAgentLoop:
    """Orchestrates LLM-driven action proposal through the governance pipeline."""

    def __init__(
        self,
        provider: LLMProvider,
        policy: PolicySet,
        agent_ids: List[str],
        seed: int = 42,
        domain: str = "decentralized finance",
    ):
        self._provider = provider
        self._policy = policy
        self._agent_ids = list(agent_ids)
        self._seed = seed
        self._domain = domain
        self._last_global_id = "genesis"
        self._last_per_agent: Dict[str, str] = {}

    def _build_tools(self) -> List[ToolDefinition]:
        return [
            ToolDefinition(
                name="submit_action",
                description="Propose an action in the Archon simulation",
                parameters={
                    "type": "object",
                    "properties": {
                        "action_type": {
                            "type": "string",
                            "enum": sorted(VALID_ACTION_TYPES),
                            "description": "The action to perform",
                        },
                        "action_params": {
                            "type": "object",
                            "description": "Parameters for the action (amount, target, etc.)",
                        },
                        "reasoning": {
                            "type": "string",
                            "description": "Chain-of-thought reasoning for audit trail",
                        },
                    },
                    "required": ["action_type", "reasoning"],
                },
            )
        ]

    def run_step(
        self,
        state: StateSnapshot,
        step_num: int,
        db_path: str,
        experiment_id: Optional[str] = None,
    ):
        """Run one simulation step: pick an agent, query LLM, submit action."""
        from archon.determinism import DeterministicRandom

        rng = DeterministicRandom(self._seed + step_num)
        agent_id = rng.choice(self._agent_ids)

        system_prompt = build_system_prompt(domain=self._domain)
        action_prompt = build_action_prompt(
            agent_id=agent_id,
            state=state,
            policy=self._policy,
        )

        tools = self._build_tools()
        tool_call = self._provider.generate_structured(
            system_prompt=system_prompt,
            action_prompt=action_prompt,
            tools=tools,
            seed=self._seed + step_num,
        )

        args = tool_call.arguments
        action_type = args.get("action_type", "MINT")
        action_params = args.get("action_params", {})
        reasoning = args.get("reasoning", "")

        # Validate action_type
        if action_type not in VALID_ACTION_TYPES:
            action_type = "MINT"
            action_params = {"amount": 100}
            reasoning = f"LLM returned invalid type, fell back to MINT"

        # Build causal parent set
        causal_parents = {self._last_global_id}
        if agent_id in self._last_per_agent and self._last_per_agent[agent_id] != self._last_global_id:
            causal_parents.add(self._last_per_agent[agent_id])

        event = submit_action(
            state=state,
            agent_id=agent_id,
            action_type=action_type,
            action_params=action_params,
            step=step_num,
            trace_id=f"tr_{step_num}",
            causal_parent_ids=sorted(causal_parents),
            policy=self._policy,
            agent_reasoning=reasoning,
            db_path=db_path,
            experiment_id=experiment_id,
        )

        self._last_global_id = event.event_id
        self._last_per_agent[agent_id] = event.event_id

        return event

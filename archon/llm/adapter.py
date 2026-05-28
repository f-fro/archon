"""
LLM Response Adapter — parses and validates raw LLM output into
governance-ready action records.

Contract:
    parse_llm_response(raw_json: str) -> LLMProposedAction
        - pure function: no side effects, no RNG, no I/O
        - rejects malformed JSON
        - rejects unknown action types
        - preserves agent reasoning for XAI audit trail
"""

import json
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator


VALID_ACTION_TYPES = frozenset({"TRANSFER", "MINT", "FREEZE_AGENT"})


class LLMProposedAction(BaseModel):
    """
    A validated action proposed by an LLM agent.
    Immutable after construction.
    """
    agent_id: str
    action_type: str
    action_params: Dict[str, Any] = Field(default_factory=dict)
    reasoning: str = Field(default="", description="Agent's chain-of-thought for XAI")

    @field_validator('action_type')
    @classmethod
    def validate_action_type(cls, v: str) -> str:
        if v not in VALID_ACTION_TYPES:
            raise ValueError(f"Unknown action_type: {v}. Must be one of {VALID_ACTION_TYPES}")
        return v

    @field_validator('action_params')
    @classmethod
    def validate_action_params(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(v, dict):
            raise ValueError("action_params must be a dict")
        return v

    model_config = {
        'frozen': True,
        'extra': 'forbid',
    }


def parse_llm_response(raw: str) -> LLMProposedAction:
    """
    Parse a raw JSON string from an LLM into a validated LLMProposedAction.

    Args:
        raw: Raw JSON string from the LLM response.

    Returns:
        LLMProposedAction — validated, immutable.

    Raises:
        ValueError: If JSON is malformed, or fields are invalid.
        json.JSONDecodeError: If the raw string is not valid JSON.
    """
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"LLM response must be a JSON object, got {type(data).__name__}")
    return LLMProposedAction(**data)


def proposed_action_to_submit_dict(
    proposed: LLMProposedAction,
    step: int,
    trace_id: str,
    causal_parent_ids: list,
) -> Dict[str, Any]:
    """
    Convert an LLMProposedAction to the dict format expected by submit_action().
    Includes agent_reasoning for XAI audit trail.
    """
    return {
        "agent_id": proposed.agent_id,
        "action_type": proposed.action_type,
        "action_params": proposed.action_params,
        "agent_reasoning": proposed.reasoning,
        "step": step,
        "trace_id": trace_id,
        "causal_parent_ids": causal_parent_ids,
    }

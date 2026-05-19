"""
Pydantic models for Archon events.
Defines the SystemicEvent model and related schemas.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from archon.determinism import canonical_json
from pydantic import BaseModel, Field, field_validator, model_validator
import hashlib


class SystemicEvent(BaseModel):
    """
    Systemic Event - the fundamental unit of change in Archon.
    Represents a governance-mediated state transition.
    """

    event_id: str
    event_version: str = "1.0"
    timestamp: datetime
    step: int
    trace_id: str
    causal_parent_ids: List[str]
    agent_id: str
    action_type: str
    action_params: Dict[str, Any] = Field(default_factory=dict)
    governance_decision: str  # ALLOW, DENY, THROTTLE, FREEZE, SANDBOX
    policy_version: str
    policy_hash: str  # sha256:...
    reason: str
    latency_ms: int = 0
    risk_snapshot_ref: Optional[str] = None
    state_before_hash: str  # sha256:...
    state_after_hash: str   # sha256:...
    event_checksum: Optional[str] = None  # sha256:... of the entire event

    @field_validator('policy_hash', 'state_before_hash', 'state_after_hash')
    @classmethod
    def validate_hash_format(cls, v: str) -> str:
        """Validate that hashes are in the correct format."""
        if not isinstance(v, str) or not v.startswith("sha256:"):
            raise ValueError('Hash must be in format "sha256:<hexdigest>"')
        return v

    @model_validator(mode='after')
    def _compute_and_validate_event_checksum(self) -> 'SystemicEvent':
        """Compute and validate the event checksum after the entire model is validated."""
        # If event_checksum is provided, check it; otherwise compute it.
        if self.event_checksum is None:
            # Compute the expected checksum
            expected = self._compute_checksum(self.model_dump(exclude={'event_checksum'}))
            object.__setattr__(self, 'event_checksum', expected)
        else:
            # If provided, check that it matches
            expected = self._compute_checksum(self.model_dump(exclude={'event_checksum'}))
            if self.event_checksum != expected:
                raise ValueError(f'Event checksum mismatch: expected {expected}, got {self.event_checksum}')
        return self

    @classmethod
    def _compute_checksum(cls, event_dict: Dict[str, Any]) -> str:
        """Compute SHA256 checksum of the event data using canonical JSON."""
        canonical = canonical_json(event_dict)
        hash_obj = hashlib.sha256(canonical.encode('utf-8'))
        return f"sha256:{hash_obj.hexdigest()}"

    model_config = {
        # Make the model immutable/frozen after creation
        'frozen': True,
        # Allow extra fields to be ignored during parsing
        'extra': 'forbid',
        # Use enum values rather than names
        'use_enum_values': True,
        # Validate assignment
        'validate_assignment': True,
    }


class GenesisEvent(SystemicEvent):
    """
    Genesis event - the first event in the system.
    Has special values for initial state.
    """

    def __init__(self, **data: Any):
        # Set default values for genesis event
        if 'event_id' not in data:
            data['event_id'] = "genesis"
        if 'timestamp' not in data:
            data['timestamp'] = datetime.fromtimestamp(0, tz=timezone.utc)
        if 'step' not in data:
            data['step'] = 0
        if 'trace_id' not in data:
            data['trace_id'] = "genesis"
        if 'causal_parent_ids' not in data:
            data['causal_parent_ids'] = ["_ROOT_"]  # Explicit root marker (Invariant 4)
        if 'agent_id' not in data:
            data['agent_id'] = "system"
        if 'action_type' not in data:
            data['action_type'] = "GENESIS"
        if 'action_params' not in data:
            data['action_params'] = {}
        if 'governance_decision' not in data:
            data['governance_decision'] = "ALLOW"
        if 'policy_version' not in data:
            data['policy_version'] = "genesis"
        if 'policy_hash' not in data:
            data['policy_hash'] = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"  # hash of empty string
        if 'reason' not in data:
            data['reason'] = "genesis"
        if 'latency_ms' not in data:
            data['latency_ms'] = 0
        if 'risk_snapshot_ref' not in data:
            data['risk_snapshot_ref'] = None
        if 'state_before_hash' not in data:
            data['state_before_hash'] = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        if 'state_after_hash' not in data:
            data['state_after_hash'] = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        # event_checksum will be computed by the model validator

        super().__init__(**data)
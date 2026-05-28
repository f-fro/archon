"""Causal graph exception types."""


class CausalValidationError(Exception):
    """Base exception for all causal validation errors."""
    pass


class ParentNotFoundError(CausalValidationError):
    """Raised when a causal parent event does not exist in the store."""
    def __init__(self, event_id: str, parent_id: str):
        self.event_id = event_id
        self.parent_id = parent_id
        super().__init__(
            f"Causal parent '{parent_id}' not found for event '{event_id}'"
        )


class CausalCycleError(CausalValidationError):
    """Raised when adding an event would create a cycle in the causal DAG."""
    def __init__(self, event_id: str, parent_id: str):
        self.event_id = event_id
        self.parent_id = parent_id
        super().__init__(
            f"Adding event '{event_id}' with parent '{parent_id}' "
            f"would create a cycle in the causal graph"
        )


class CausalMonotonicityError(CausalValidationError):
    """Raised when an event's step is less than a parent event's step."""
    def __init__(self, event_id: str, step: int, parent_id: str, parent_step: int):
        self.event_id = event_id
        self.step = step
        self.parent_id = parent_id
        self.parent_step = parent_step
        super().__init__(
            f"Event '{event_id}' has step {step} which is less than "
            f"parent '{parent_id}' step {parent_step}"
        )

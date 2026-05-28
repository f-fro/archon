"""
Replay Engine exception types for Archon Observatory.
"""


class ReplayError(Exception):
    """Base exception for all replay engine errors."""
    pass


class ReplayHashMismatch(ReplayError):
    """
    Raised when the reconstructed state hash does not match
    the event's state_after_hash.
    """
    def __init__(self, step: int, event_id: str, expected: str, actual: str):
        self.step = step
        self.event_id = event_id
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"Hash mismatch at step {step}, event {event_id}: "
            f"expected {expected}, actual {actual}"
        )


class ReplayOrderViolation(ReplayError):
    """
    Raised when events are not in canonical order.
    """
    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class InvalidTransition(ReplayError):
    """
    Raised when an event cannot be applied to the current state.
    """
    def __init__(self, step: int, event_id: str, reason: str):
        self.step = step
        self.event_id = event_id
        self.reason = reason
        super().__init__(
            f"Invalid transition at step {step}, event {event_id}: {reason}"
        )

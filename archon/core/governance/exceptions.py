"""
Governance Engine exception types for Archon Observatory.
"""


class GovernanceError(Exception):
    """Base exception for all governance engine errors."""
    pass


class UnknownConditionKey(GovernanceError):
    """
    Raised when a policy rule contains an unknown condition key.
    Validated at policy load time, not at evaluate() time.
    """
    def __init__(self, rule_id: str, key: str):
        self.rule_id = rule_id
        self.key = key
        super().__init__(f"Rule '{rule_id}' contains unknown condition key: '{key}'")


class PolicyHashMismatch(GovernanceError):
    """
    Raised when a stored policy hash does not match the recomputed hash.
    """
    def __init__(self, expected: str, actual: str):
        self.expected = expected
        self.actual = actual
        super().__init__(f"Policy hash mismatch: expected {expected}, actual {actual}")

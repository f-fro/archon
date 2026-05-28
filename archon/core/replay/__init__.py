"""Replay Engine — deterministic replay, verification, and state reconstruction."""
from archon.core.replay.engine import ReplayEngine
from archon.core.replay.state_reducer import reduce_state, apply_noop, ACTION_DISPATCH
from archon.core.replay.verifier import verify_integrity, verify_final_state, verify_experiment, VerificationReport
from archon.core.replay.exceptions import (
    ReplayError,
    ReplayHashMismatch,
    ReplayOrderViolation,
    InvalidTransition,
)

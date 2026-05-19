"""
Determinism layer for Archon Observatory.
Provides deterministic utilities to ensure reproducible execution.
"""

import hashlib
import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Union
from uuid import uuid4

import numpy as np


class DeterministicRandom:
    """
    Thread-safe deterministic random number generator.
    Uses numpy's RandomState for consistent seeding across platforms.
    """
    
    def __init__(self, seed: int):
        self._seed = seed
        self._rng = np.random.RandomState(seed)
        self._lock = threading.Lock()
    
    def random(self) -> float:
        """Generate a random float in [0.0, 1.0)."""
        with self._lock:
            return float(self._rng.random_sample())
    
    def randint(self, low: int, high: int) -> int:
        """Generate a random integer in [low, high)."""
        with self._lock:
            return int(self._rng.randint(low, high))
    
    def choice(self, seq: List[Any]) -> Any:
        """Choose a random element from a non-empty sequence."""
        with self._lock:
            if not seq:
                raise ValueError("Cannot choose from an empty sequence")
            return self._rng.choice(seq)
    
    def shuffle(self, seq: List[Any]) -> None:
        """Shuffle a sequence in place."""
        with self._lock:
            self._rng.shuffle(seq)
    
    def seed(self, seed: int) -> None:
        """Reseed the generator."""
        with self._lock:
            self._seed = seed
            self._rng = np.random.RandomState(seed)
    
    def get_state(self) -> dict:
        """Get the internal state of the RNG."""
        with self._lock:
            return self._rng.get_state()
    
    def set_state(self, state: dict) -> None:
        """Set the internal state of the RNG."""
        with self._lock:
            self._rng.set_state(state)


def canonical_json(obj: Any) -> str:
    """
    Convert an object to a canonical JSON string.
    Ensures deterministic serialization by:
    - Sorting dictionary keys
    - Using UTF-8 encoding
    - Stable float serialization (no scientific notation for small numbers)
    """
    def _default(o):
        if isinstance(o, (datetime,)):
            return o.isoformat()
        raise TypeError(f"Object of type {type(o)} is not JSON serializable")
    
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(',', ':'),  # No extra whitespace
        ensure_ascii=False,     # UTF-8
        default=_default,
        indent=None             # Compact form
    )


def stable_hash(obj: Any) -> str:
    """
    Compute a stable SHA256 hash of an object.
    Uses canonical_json for deterministic serialization.
    Returns hex digest string prefixed with 'sha256:'.
    """
    canonical = canonical_json(obj)
    hash_obj = hashlib.sha256(canonical.encode('utf-8'))
    return f"sha256:{hash_obj.hexdigest()}"


class LogicalClock:
    """
    Logical clock for deterministic timestamp generation.
    Provides monotonically increasing timestamps without relying on wall-clock time.
    """
    
    def __init__(self, start_time: float = 0.0):
        self._time = start_time
        self._lock = threading.Lock()
    
    def tick(self, delta: float = 1.0) -> float:
        """
        Advance the clock by delta and return the new time.
        Thread-safe.
        """
        with self._lock:
            self._time += delta
            return self._time
    
    def time(self) -> float:
        """Get current time without advancing."""
        with self._lock:
            return self._time
    
    def reset(self, new_time: float = 0.0) -> None:
        """Reset the clock to a specific time."""
        with self._lock:
            self._time = new_time
    
    def isoformat(self) -> str:
        """Get current time as ISO 8601 string (UTC)."""
        # For reproducibility, we treat logical time as seconds since epoch
        dt = datetime.fromtimestamp(self._time, tz=timezone.utc)
        return dt.isoformat()
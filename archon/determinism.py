"""
Determinism layer for Archon Observatory.
Provides deterministic utilities to ensure reproducible execution.
"""

import hashlib
import json
import math
import re
import threading
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Union

import numpy as np


class DeterminismError(Exception):
    """Raised when a determinism violation is detected."""
    pass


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
    
    def uniform(self, low: float, high: float) -> float:
        """Generate a random float in [low, high)."""
        with self._lock:
            return float(self._rng.uniform(low, high))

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


def _canonical_datetime(dt: datetime) -> str:
    """
    Convert a datetime to canonical ISO 8601 string.
    Always UTC, always Z suffix, fixed 6-digit microsecond precision.
    """
    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


_ISO_DATETIME_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}'
)


def _prepare(obj: Any) -> Any:
    """
    Recursively normalize an object for canonical serialization.
    
    Applies:
    - Unicode NFC normalization to all strings
    - Float normalization (-0.0 -> 0.0, NaN/Inf -> DeterminismError)
    - Datetime canonicalization (always Z format)
    - ISO datetime string detection and normalization
    """
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise DeterminismError(
                f"Cannot serialize non-finite float: {obj!r}"
            )
        if obj == 0.0:
            return 0.0
        return obj
    if isinstance(obj, str):
        normalized = unicodedata.normalize("NFC", obj)
        if _ISO_DATETIME_RE.match(normalized):
            try:
                dt = datetime.fromisoformat(normalized)
                if dt.tzinfo is not None:
                    return _canonical_datetime(dt)
            except (ValueError, TypeError):
                pass
        return normalized
    if isinstance(obj, datetime):
        return _canonical_datetime(obj)
    if isinstance(obj, dict):
        return {_prepare(k): _prepare(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_prepare(item) for item in obj]
    return obj


def canonical_json(obj: Any) -> str:
    """
    Convert an object to a canonical JSON string.
    Ensures deterministic serialization by:
    - Normalizing floats (-0.0 -> 0.0, rejecting NaN/Inf)
    - Normalizing unicode (NFC)
    - Canonicalizing datetimes (UTC, Z suffix, fixed microseconds)
    - Sorting dictionary keys
    - Using UTF-8 encoding
    - Compact separators (no whitespace)
    """
    prepared = _prepare(obj)
    return json.dumps(
        prepared,
        sort_keys=True,
        separators=(',', ':'),
        ensure_ascii=False,
        indent=None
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
        dt = datetime.fromtimestamp(self._time, tz=timezone.utc)
        return dt.isoformat()

"""
Event-specific hashing utilities for Archon Observatory.
Uses deterministic hashing functions from determinism.py.
"""

from archon.determinism import canonical_json, stable_hash
import hashlib
import json
from typing import Any, Dict, Union


def compute_event_hash(event_data: Dict[str, Any]) -> str:
    """
    Compute the SHA256 hash of an event dictionary (excluding the event_checksum field).
    Uses canonical_json for deterministic serialization.
    Returns a string in the format "sha256:<hexdigest>".
    """
    # Create a copy without the event_checksum field
    event_copy = event_data.copy()
    event_copy.pop('event_checksum', None)
    
    # Convert to canonical JSON and hash
    canonical = canonical_json(event_copy)
    hash_obj = hashlib.sha256(canonical.encode('utf-8'))
    return f"sha256:{hash_obj.hexdigest()}"


def compute_state_hash(state: Dict[str, Any]) -> str:
    """
    Compute the SHA256 hash of a state dictionary.
    Uses canonical_json for deterministic serialization.
    Returns a string in the format "sha256:<hexdigest>".
    """
    return stable_hash(state)


def compute_risk_snapshot_hash(risk_snapshot: Dict[str, Any]) -> str:
    """
    Compute the SHA256 hash of a risk snapshot dictionary.
    Uses canonical_json for deterministic serialization.
    Returns a string in the format "sha256:<hexdigest>".
    """
    return stable_hash(risk_snapshot)


def validate_hash_format(hash_str: str) -> bool:
    """
    Validate that a string is in the format "sha256:<64 hex characters>".
    """
    if not isinstance(hash_str, str):
        return False
    if not hash_str.startswith("sha256:"):
        return False
    hex_part = hash_str[7:]
    if len(hex_part) != 64:
        return False
    try:
        int(hex_part, 16)
    except ValueError:
        return False
    return True
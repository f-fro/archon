"""
Event Validator for Archon Observatory.
Validates events against JSON Schema.
"""

import json
import jsonschema
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Dict, Any, Optional

# Path to the JSON schema file
SCHEMA_PATH = Path(__file__).parent.parent.parent / "schemas" / "event.schema.json"


@lru_cache(maxsize=1)
def _load_schema() -> Dict[str, Any]:
    """Load the JSON schema from disk (cached, immutable)."""
    with open(SCHEMA_PATH, 'r') as f:
        return json.load(f)


def load_event_schema() -> Dict[str, Any]:
    """Load and return a defensive deep copy of the JSON schema."""
    return deepcopy(_load_schema())


def validate_event(event_dict: Dict[str, Any]) -> None:
    """
    Validate an event dictionary against the JSON schema.
    Raises jsonschema.exceptions.ValidationError if the event is invalid.
    """
    schema = load_event_schema()
    jsonschema.validate(instance=event_dict, schema=schema)

"""
Event Validator for Archon Observatory.
Validates events against JSON Schema.
"""

import json
import jsonschema
from pathlib import Path
from typing import Dict, Any, Optional

# Path to the JSON schema file
SCHEMA_PATH = Path(__file__).parent.parent.parent / "schemas" / "event.schema.json"

# Cache the schema to avoid loading it multiple times
_schema_cache: Optional[Dict[str, Any]] = None

def load_event_schema() -> Dict[str, Any]:
    """Load and cache the JSON schema for events."""
    global _schema_cache
    if _schema_cache is None:
        with open(SCHEMA_PATH, 'r') as f:
            _schema_cache = json.load(f)
    return _schema_cache

def validate_event(event_dict: Dict[str, Any]) -> None:
    """
    Validate an event dictionary against the JSON schema.
    Raises jsonschema.exceptions.ValidationError if the event is invalid.
    """
    schema = load_event_schema()
    jsonschema.validate(instance=event_dict, schema=schema)
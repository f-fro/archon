"""
Event Store for Archon Observatory.
Implements an append-only event store using SQLite.
"""

import sqlite3
import json
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from archon.core.events.models import SystemicEvent
from archon.core.events.validator import validate_event
from archon.core.events.hashing import compute_state_hash, validate_hash_format
from archon.determinism import canonical_json, stable_hash


class EventStore:
    """
    Append-only event store using SQLite.
    Events are immutable once stored.
    """

    def __init__(self, db_path: str = "archon_events.sqlite"):
        """Initialize the event store with a SQLite database."""
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        """Initialize the database schema if it doesn't exist."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    event_version TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    trace_id TEXT NOT NULL,
                    causal_parent_ids TEXT NOT NULL,  -- JSON array
                    agent_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    action_params TEXT NOT NULL,      -- JSON object
                    governance_decision TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    policy_hash TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    risk_snapshot_ref TEXT,           -- Can be NULL
                    agent_reasoning TEXT,
                    state_before_hash TEXT NOT NULL,
                    state_after_hash TEXT NOT NULL,
                    experiment_id TEXT,
                    event_checksum TEXT NOT NULL,
                    CHECK (json_valid(causal_parent_ids)),
                    CHECK (json_valid(action_params))
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS experiments (
                    experiment_id TEXT PRIMARY KEY,
                    seed INTEGER NOT NULL,
                    runtime_version TEXT NOT NULL,
                    schema_version TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    policy_hash TEXT NOT NULL,
                    event_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
            """)
            # Create triggers to prevent updates and deletes
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS prevent_update
                BEFORE UPDATE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'Events are immutable. Updates are not allowed.');
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS prevent_delete
                BEFORE DELETE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'Events are immutable. Deletes are not allowed.');
                END;
            """)
            # Migration: add cost column if missing (existing databases)
            try:
                conn.execute("ALTER TABLE events ADD COLUMN cost TEXT NOT NULL DEFAULT '{}'")
            except sqlite3.OperationalError:
                pass  # Column already exists
            conn.commit()

    def append_event(self, event: SystemicEvent) -> str:
        """
        Append an event to the store.
        Returns the event_id of the stored event.
        """
        # Convert event to JSON-compatible dictionary for validation and storage
        # mode='json' converts datetime to ISO string and other types to JSON-safe values
        event_dict = event.model_dump(mode='json')
        
        # Validate the event against JSON schema before storage
        validate_event(event_dict)
        
        # Prepare data for SQLite insertion
        # Convert complex fields to JSON strings
        data_to_store = {
            'event_id': event_dict['event_id'],
            'event_version': event_dict['event_version'],
            'timestamp': event_dict['timestamp'],
            'step': event_dict['step'],
            'trace_id': event_dict['trace_id'],
            'causal_parent_ids': json.dumps(event_dict['causal_parent_ids']),
            'agent_id': event_dict['agent_id'],
            'action_type': event_dict['action_type'],
            'action_params': json.dumps(event_dict['action_params']),
            'governance_decision': event_dict['governance_decision'],
            'policy_version': event_dict['policy_version'],
            'policy_hash': event_dict['policy_hash'],
            'reason': event_dict['reason'],
            'latency_ms': event_dict['latency_ms'],
            'risk_snapshot_ref': event_dict['risk_snapshot_ref'],
            'agent_reasoning': event_dict.get('agent_reasoning'),
            'state_before_hash': event_dict['state_before_hash'],
            'state_after_hash': event_dict['state_after_hash'],
            'experiment_id': event_dict.get('experiment_id'),
            'event_checksum': event_dict['event_checksum'],
            'cost': json.dumps(event_dict.get('cost', {}))
        }
        
        # Insert into database
        with sqlite3.connect(self.db_path) as conn:
            placeholders = ', '.join(['?'] * len(data_to_store))
            columns = ', '.join(data_to_store.keys())
            conn.execute(
                f"INSERT INTO events ({columns}) VALUES ({placeholders})",
                list(data_to_store.values())
            )
            conn.commit()
        
        return event_dict['event_id']

    def get_event_by_id(self, event_id: str) -> Optional[SystemicEvent]:
        """Retrieve an event by its ID."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                "SELECT * FROM events WHERE event_id = ?",
                (event_id,)
            )
            row = cursor.fetchone()
            if row is None:
                return None
            
            # Convert row to dictionary and reconstruct complex fields
            event_dict = dict(row)
            event_dict['causal_parent_ids'] = json.loads(event_dict['causal_parent_ids'])
            event_dict['action_params'] = json.loads(event_dict['action_params'])
            event_dict['cost'] = json.loads(event_dict.get('cost', '{}'))
            # Convert timestamp string to datetime
            event_dict['timestamp'] = datetime.fromisoformat(event_dict['timestamp'])
            return SystemicEvent(**event_dict)

    def get_events_range(self, start_step: int, end_step: int) -> List[SystemicEvent]:
        """Retrieve events within a step range (inclusive)."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                "SELECT * FROM events WHERE step BETWEEN ? AND ? ORDER BY step, event_id",
                (start_step, end_step)
            )
            rows = cursor.fetchall()
            
            events = []
            for row in rows:
                event_dict = dict(row)
                event_dict['causal_parent_ids'] = json.loads(event_dict['causal_parent_ids'])
                event_dict['action_params'] = json.loads(event_dict['action_params'])
                event_dict['cost'] = json.loads(event_dict.get('cost', '{}'))
                event_dict['timestamp'] = datetime.fromisoformat(event_dict['timestamp'])
                events.append(SystemicEvent(**event_dict))
            
            return events

    def get_latest_event(self) -> Optional[SystemicEvent]:
        """Get the most recent event by step."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                "SELECT * FROM events ORDER BY step DESC LIMIT 1"
            )
            row = cursor.fetchone()
            if row is None:
                return None
            
            event_dict = dict(row)
            event_dict['causal_parent_ids'] = json.loads(event_dict['causal_parent_ids'])
            event_dict['action_params'] = json.loads(event_dict['action_params'])
            event_dict['cost'] = json.loads(event_dict.get('cost', '{}'))
            event_dict['timestamp'] = datetime.fromisoformat(event_dict['timestamp'])
            return SystemicEvent(**event_dict)

    def get_event_count(self) -> int:
        """Get the total number of events stored."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("SELECT COUNT(*) FROM events")
            return cursor.fetchone()[0]

    def create_experiment(self, experiment_id: str, seed: int,
                           runtime_version: str, schema_version: str,
                           policy_version: str, policy_hash: str) -> None:
        """Create an experiment manifest row."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO experiments "
                "(experiment_id, seed, runtime_version, schema_version, "
                "policy_version, policy_hash, event_count, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
                (experiment_id, seed, runtime_version, schema_version,
                 policy_version, policy_hash,
                 datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()

    def get_experiment(self, experiment_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve an experiment manifest."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                "SELECT * FROM experiments WHERE experiment_id = ?",
                (experiment_id,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def increment_experiment_count(self, experiment_id: str) -> None:
        """Atomically increment the event count for an experiment."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE experiments SET event_count = event_count + 1 "
                "WHERE experiment_id = ?",
                (experiment_id,)
            )
            conn.commit()

    def get_all_experiments(self) -> List[Dict[str, Any]]:
        """List all experiment manifests ordered by creation time."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                "SELECT * FROM experiments ORDER BY created_at"
            )
            return [dict(row) for row in cursor.fetchall()]


def append_event(
    proposed_action: Dict[str, Any],
    governance_decision: Dict[str, Any],
    state_before: Dict[str, Any],
    state_after: Dict[str, Any],
    risk_snapshot: Optional[Dict[str, Any]] = None,
    db_path: str = "archon_events.sqlite",
    experiment_id: Optional[str] = None,
) -> SystemicEvent:
    """
    Main pipeline for appending an event:
    Proposed Action → Governance Decision → Validation → Hashing → Immutable Append
    
    Args:
        proposed_action: The action proposed by an agent. Must contain:
            - agent_id (str)
            - action_type (str)
            - action_params (dict)
            - step (int): the global step number
            - trace_id (str): the trace identifier
            - causal_parent_ids (list of str): list of parent event IDs
        governance_decision: The decision from the governance engine. Must contain:
            - decision (str): one of ALLOW, DENY, THROTTLE, FREEZE, SANDBOX
            - policy_version (str)
            - policy_hash (str): in format 'sha256:<64 hex characters>'
            - reason (str, optional)
            - latency_ms (int, optional, default 0)
        state_before: System state before the action (dict)
        state_after: System state after the action (dict)
        risk_snapshot: Risk snapshot at the time of the event (optional, dict). If provided, must contain 'snapshot_id'.
        db_path: Path to the SQLite database
        experiment_id: Optional experiment manifest ID (I10).
    
    Returns:
        The created and stored SystemicEvent
    """
    # 1. Validate governance decision (Invariant 7)
    _validate_governance_decision(governance_decision)
    
    # 2. Extract required fields from proposed_action
    required_action_fields = ['agent_id', 'action_type', 'action_params', 'step', 'trace_id', 'causal_parent_ids']
    for field in required_action_fields:
        if field not in proposed_action:
            raise ValueError(f"proposed_action missing required field: {field}")
    
    agent_id = proposed_action['agent_id']
    action_type = proposed_action['action_type']
    action_params = proposed_action['action_params']
    step = proposed_action['step']
    trace_id = proposed_action['trace_id']
    causal_parent_ids = proposed_action['causal_parent_ids']
    agent_reasoning = proposed_action.get('agent_reasoning')
    cost = proposed_action.get('cost', {})
    
    # 3. Validate that causal_parent_ids is a list of strings
    if not isinstance(causal_parent_ids, list) or not all(isinstance(pid, str) for pid in causal_parent_ids):
        raise ValueError("causal_parent_ids must be a list of strings")
    
    # 3b. Canonicalize ordering for deterministic hashing (P6)
    causal_parent_ids = sorted(causal_parent_ids)
    
    # 4. Use deterministic timestamp based on step (treat step as seconds since epoch)
    # This ensures that identical steps produce identical timestamps without using wall-clock time.
    timestamp = datetime.fromtimestamp(step, tz=timezone.utc)
    
    # 5. Compute state hashes
    state_before_hash = compute_state_hash(state_before)
    state_after_hash = compute_state_hash(state_after)

    # 5b. Hash chain validation: state_before_hash must match last event's state_after_hash
    _validate_hash_chain(state_before_hash, db_path)

    # 6. Risk snapshot reference
    risk_snapshot_ref = None
    if risk_snapshot is not None:
        if 'snapshot_id' not in risk_snapshot:
            raise ValueError("Risk snapshot must contain 'snapshot_id' field")
        risk_snapshot_ref = risk_snapshot['snapshot_id']
    
    # 7. Extract governance decision fields
    decision = governance_decision['decision']
    policy_version = governance_decision['policy_version']
    policy_hash = governance_decision['policy_hash']
    reason = governance_decision.get('reason', '')
    latency_ms = governance_decision.get('latency_ms', 0)
    
    # 8. Build event data for event_id computation (excluding event_id and event_checksum)
    # We include all fields that make the event unique and deterministic.
    event_id_data = {
        'step': step,
        'trace_id': trace_id,
        'causal_parent_ids': sorted(causal_parent_ids),  # sort for deterministic order
        'agent_id': agent_id,
        'action_type': action_type,
        'action_params': action_params,
        'governance_decision': decision,
        'policy_version': policy_version,
        'policy_hash': policy_hash,
        'reason': reason,
        'latency_ms': latency_ms,
        'risk_snapshot_ref': risk_snapshot_ref,
        'agent_reasoning': agent_reasoning,
        'state_before_hash': state_before_hash,
        'state_after_hash': state_after_hash,
        'experiment_id': experiment_id,
        'cost': cost,
    }
    
    # Compute event_id as a stable hash of the above data
    event_id_hash = stable_hash(event_id_data)
    # Use a prefix to make it more readable (optional, but helpful)
    event_id = f"evt_{event_id_hash}"
    
    # 9. Build the full event data (including event_id and timestamp)
    event_data = {
        'event_id': event_id,
        'event_version': '1.0',
        'timestamp': timestamp,
        'step': step,
        'trace_id': trace_id,
        'causal_parent_ids': causal_parent_ids,  # already canonically sorted (P6)
        'agent_id': agent_id,
        'action_type': action_type,
        'action_params': action_params,
        'governance_decision': decision,
        'policy_version': policy_version,
        'policy_hash': policy_hash,
        'reason': reason,
        'latency_ms': latency_ms,
        'risk_snapshot_ref': risk_snapshot_ref,
        'agent_reasoning': agent_reasoning,
        'experiment_id': experiment_id,
        'state_before_hash': state_before_hash,
        'state_after_hash': state_after_hash,
        'cost': cost,
        # event_checksum will be computed by the SystemicEvent model
    }
    
    # 10. Create event (this will compute the event_checksum via model validator)
    event = SystemicEvent(**event_data)
    
    # 11. Validate the event against JSON schema (Invariant 8)
    # Use mode='json' to ensure datetime objects are converted to ISO strings
    validate_event(event.model_dump(mode='json'))
    
    # 12. Store the event and update experiment count
    store = EventStore(db_path)
    store.append_event(event)
    if experiment_id is not None:
        store.increment_experiment_count(experiment_id)
    
    return event


def _validate_hash_chain(state_before_hash: str, db_path: str) -> None:
    """Verify state_before_hash matches the last event's state_after_hash."""
    temp_store = EventStore(db_path)
    last_event = temp_store.get_latest_event()
    if last_event is not None and state_before_hash != last_event.state_after_hash:
        raise ValueError(
            f"Hash chain broken: new state_before_hash {state_before_hash} "
            f"!= last event's state_after_hash {last_event.state_after_hash} "
            f"(event {last_event.event_id}, step {last_event.step})"
        )


def _validate_governance_decision(decision: Dict[str, Any]) -> None:
    """Validate that a governance decision contains required fields."""
    from archon.core.governance.models import DecisionType

    required_fields = ['decision', 'policy_version', 'policy_hash']
    for field in required_fields:
        if field not in decision:
            raise ValueError(f"Governance decision missing required field: {field}")
    
    valid = [d.value for d in DecisionType]
    if decision['decision'] not in valid:
        raise ValueError(f"Invalid governance decision: {decision['decision']}. Must be one of {valid}")
    
    if not validate_hash_format(decision['policy_hash']):
        raise ValueError(f"policy_hash must be in format 'sha256:<64 hex characters>': {decision['policy_hash']}")


# ============================================================
# P7: Causal graph validation — delegates to CausalGraph engine
# ============================================================

def validate_parent_exists(event_id: str, store: EventStore) -> bool:
    """
    Validate that an event_id exists in the store.
    Returns False for _ROOT_ (the sentinel root marker).
    """
    if event_id == "_ROOT_":
        return True
    return store.get_event_by_id(event_id) is not None


def validate_acyclic(event_id: str, causal_parent_ids: list, store: EventStore) -> bool:
    """
    Validate that adding an event does not create a cycle.
    Builds the causal graph from the store and performs cycle detection.
    """
    from archon.core.causality import CausalGraph
    graph = CausalGraph.build(store)
    try:
        graph._validate_acyclic(event_id, causal_parent_ids)
        return True
    except Exception:
        return False
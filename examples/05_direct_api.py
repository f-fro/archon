"""
Programmatic API usage — create events directly without the CLI.
"""

import gc
import os
from datetime import datetime, timezone
from archon.core.events.models import SystemicEvent, GenesisEvent
from archon.core.events.store import EventStore
from archon.core.events.hashing import compute_state_hash

db = "direct_api_demo.sqlite"
if os.path.exists(db):
    os.unlink(db)

store = EventStore(db)

store.append_event(GenesisEvent())

ev = SystemicEvent(
    event_id="evt_demo_001",
    event_version="1.0",
    timestamp=datetime.fromtimestamp(1, tz=timezone.utc),
    step=1,
    trace_id="tr_demo",
    causal_parent_ids=["genesis"],
    agent_id="alice",
    action_type="MINT",
    action_params={"amount": 100},
    governance_decision="ALLOW",
    policy_version="policy_v1",
    policy_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    reason="demo",
    latency_ms=0,
    risk_snapshot_ref=None,
    state_before_hash=compute_state_hash({}),
    state_after_hash=compute_state_hash({"step": 1, "agents": {"alice": {"balance": 100}}}),
)

store.append_event(ev)
print(f"Appended {ev.event_id}, checksum={ev.event_checksum}")

retrieved = store.get_event_by_id("evt_demo_001")
print(f"Retrieved: step={retrieved.step}, agent={retrieved.agent_id}, action={retrieved.action_type}")

gc.collect()
os.unlink(db)

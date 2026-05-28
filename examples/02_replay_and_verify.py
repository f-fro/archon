"""
Replay a simulation and verify integrity.
"""

import gc
import os
import tempfile

from archon.cli import cmd_run, build_parser
from archon.core.events.store import EventStore
from archon.core.replay import verify_integrity

db = tempfile.mktemp(suffix=".sqlite")

parser = build_parser()
cmd_run(parser.parse_args([
    "run", "--steps", "10", "--seed", "99",
    "--db", db, "--no-verify", "--agents", "alice", "bob",
]))

gc.collect()

store = EventStore(db)
# Step 0 is genesis — verify from step 1 onwards
events = store.get_events_range(1, 100)
print(f"Verifying {len(events)} events (excluding genesis)")

report = verify_integrity(events)
print(f"Integrity: {'PASS' if report.passed else 'FAIL'}")
print(report)

gc.collect()
try:
    os.unlink(db)
except PermissionError:
    pass

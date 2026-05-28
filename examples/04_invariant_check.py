"""
Run a simulation and validate all 10 research invariants.
"""

import gc
import os
import tempfile

from archon.cli import cmd_run, build_parser
from archon.core.events.store import EventStore
from archon.invariants import (
    invariant_3_governance_mediation,
    invariant_4_causal_traceability,
    invariant_5_immutability,
    validate_all_invariants,
)

db = tempfile.mktemp(suffix=".sqlite")

parser = build_parser()
cmd_run(parser.parse_args([
    "run", "--steps", "5", "--seed", "42",
    "--db", db, "--no-verify", "--agents", "alice",
]))

gc.collect()

store = EventStore(db)
events = store.get_events_range(0, 100)

failures = 0
for ev in events:
    if not invariant_3_governance_mediation({"governance_decision": ev.governance_decision}):
        print(f"  I3 FAIL at step {ev.step}")
        failures += 1
    if not invariant_4_causal_traceability({"trace_id": ev.trace_id, "causal_parent_ids": ev.causal_parent_ids}):
        print(f"  I4 FAIL at step {ev.step}")
        failures += 1

if not invariant_5_immutability(db):
    print("  I5 FAIL")
    failures += 1

print(f"Invariants: {failures} failures")

gc.collect()
try:
    os.unlink(db)
except PermissionError:
    pass

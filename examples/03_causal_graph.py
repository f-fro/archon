"""
Demonstrate causal graph traversal via CLI command.
"""

import gc
import os
import tempfile

from archon.cli import cmd_run, build_parser
from archon.core.events.store import EventStore
from archon.core.causality import CausalGraph

db = tempfile.mktemp(suffix=".sqlite")

parser = build_parser()
cmd_run(parser.parse_args([
    "run", "--steps", "6", "--seed", "7",
    "--db", db, "--no-verify", "--agents", "alice", "bob", "carol",
]))

gc.collect()

store = EventStore(db)
graph = CausalGraph.build(store)

latest = store.get_latest_event()
chain = graph.causal_chain(latest.event_id)
print(f"Causal chain length: {len(chain)}")
for eid in chain[:5]:
    ev = store.get_event_by_id(eid)
    if ev:
        print(f"  {ev.step}: {eid[:36]}... by {ev.agent_id} -> {ev.action_type}")

gc.collect()
try:
    os.unlink(db)
except PermissionError:
    pass

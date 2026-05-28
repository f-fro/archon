"""
Minimal simulation — run 5 steps with default agents.
Shows the basic CLI workflow.
"""

from archon.cli import cmd_run, build_parser

parser = build_parser()
args = parser.parse_args([
    "run", "--steps", "5", "--seed", "42",
    "--agents", "alice", "bob",
])
cmd_run(args)

"""
Tests for the Archon CLI.
Tests parsing, command dispatch, and integration with the event pipeline.
"""

import gc
import os
import tempfile
from archon.cli import build_parser, cmd_run, cmd_replay, cmd_audit


# ============================================================
# Test 1: Parser accepts all commands
# ============================================================
def test_parser_accepts_run():
    parser = build_parser()
    args = parser.parse_args(["run", "--steps", "5", "--seed", "0"])
    assert args.command == "run"
    assert args.steps == 5
    assert args.seed == 0
    assert args.agents == ["alice", "bob", "carol"]
    assert args.policy is None


# ============================================================
# Test 2: Parser accepts agents override
# ============================================================
def test_parser_agents_override():
    parser = build_parser()
    args = parser.parse_args(["run", "--agents", "x", "y"])
    assert args.agents == ["x", "y"]


# ============================================================
# Test 2b: Parser accepts --llm flag
# ============================================================
def test_parser_accepts_llm():
    parser = build_parser()
    args = parser.parse_args(["run", "--llm", "mock", "--steps", "3"])
    assert args.llm == "mock"
    assert args.steps == 3


# ============================================================
# Test 3: Parser accepts replay
# ============================================================
def test_parser_accepts_replay():
    parser = build_parser()
    args = parser.parse_args(["replay", "--db", "test.sqlite"])
    assert args.command == "replay"
    assert args.db == "test.sqlite"


# ============================================================
# Test 4: Parser accepts audit
# ============================================================
def test_parser_accepts_audit():
    parser = build_parser()
    args = parser.parse_args(["audit", "--db", "test.sqlite"])
    assert args.command == "audit"
    assert args.db == "test.sqlite"


# ============================================================
# Test 5: Parser rejects unknown commands
# ============================================================
def test_parser_rejects_unknown():
    parser = build_parser()
    try:
        parser.parse_args(["unknown_cmd"])
        assert False, "Should have raised SystemExit"
    except SystemExit:
        pass


# ============================================================
# Test 6: cmd_run creates a working database
# ============================================================
def test_cmd_run_creates_db():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(["run", "--steps", "3", "--seed", "1", "--db", db,
                                   "--agents", "alice", "bob"])
        rc = cmd_run(args)
        assert rc == 0
        assert os.path.exists(db)
    finally:
        _cleanup(db)


# ============================================================
# Test 7: cmd_run with policy file
# ============================================================
def test_cmd_run_with_policy():
    db = tempfile.mktemp(suffix=".sqlite")
    policy_path = os.path.join(os.path.dirname(__file__), "..", "policies", "demo.yaml")
    try:
        parser = build_parser()
        args = parser.parse_args(["run", "--steps", "3", "--seed", "42",
                                   "--db", db, "--policy", policy_path])
        rc = cmd_run(args)
        assert rc == 0
    finally:
        _cleanup(db)


# ============================================================
# Test 8: cmd_run with --llm mock
# ============================================================
def test_cmd_run_with_llm_mock():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        args = parser.parse_args(["run", "--steps", "3", "--seed", "1",
                                   "--db", db, "--agents", "alice", "bob",
                                   "--llm", "mock"])
        rc = cmd_run(args)
        assert rc == 0
        assert os.path.exists(db)
    finally:
        _cleanup(db)


# ============================================================
# Test 9: cmd_replay on a run database
# ============================================================
def test_cmd_replay_after_run():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        run_args = parser.parse_args(["run", "--steps", "5", "--seed", "7",
                                       "--db", db, "--agents", "alice"])
        cmd_run(run_args)

        gc.collect()
        replay_args = parser.parse_args(["replay", "--db", db])
        rc = cmd_replay(replay_args)
        assert rc == 0
    finally:
        _cleanup(db)


# ============================================================
# Test 10: cmd_replay on missing DB returns error
# ============================================================
def test_cmd_replay_missing_db():
    parser = build_parser()
    args = parser.parse_args(["replay", "--db", "nonexistent.sqlite"])
    rc = cmd_replay(args)
    assert rc == 1


# ============================================================
# Test 11: cmd_audit on a run database
# ============================================================
def test_cmd_audit_after_run():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        run_args = parser.parse_args(["run", "--steps", "2", "--seed", "3",
                                       "--db", db, "--agents", "alice"])
        cmd_run(run_args)

        gc.collect()
        audit_args = parser.parse_args(["audit", "--db", db])
        rc = cmd_audit(audit_args)
        assert rc == 0
    finally:
        _cleanup(db)


# ============================================================
# Test 12: cmd_audit on specific event
# ============================================================
def test_cmd_audit_specific_event():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        run_args = parser.parse_args(["run", "--steps", "1", "--seed", "0",
                                       "--db", db, "--agents", "alice"])
        cmd_run(run_args)

        gc.collect()
        from archon.core.events.store import EventStore
        store = EventStore(db)
        events = store.get_events_range(1, 100)
        first_id = events[0].event_id

        audit_args = parser.parse_args(["audit", "--db", db, "--event", first_id])
        rc = cmd_audit(audit_args)
        assert rc == 0
    finally:
        _cleanup(db)


# ============================================================
# Test 13: cmd_audit on missing event returns error
# ============================================================
def test_cmd_audit_missing_event():
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        parser = build_parser()
        run_args = parser.parse_args(["run", "--steps", "1", "--seed", "0",
                                       "--db", db, "--agents", "alice"])
        cmd_run(run_args)

        audit_args = parser.parse_args(["audit", "--db", db, "--event", "evt_sha256:nonexistent"])
        rc = cmd_audit(audit_args)
        assert rc == 1
    finally:
        _cleanup(db)


# ============================================================
# Cleanup helper
# ============================================================
def _cleanup(db):
    gc.collect()
    try:
        os.unlink(db)
    except PermissionError:
        pass

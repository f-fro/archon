"""
Property-based tests for Layer 1 Event Engine determinism and consistency.
Uses Hypothesis for fuzz testing.
"""
import gc, json, os, sqlite3, tempfile
from datetime import datetime, timezone

from hypothesis import given, assume, settings, strategies as st
from archon.determinism import canonical_json, stable_hash
from archon.core.events.models import SystemicEvent, GenesisEvent
from archon.core.events.hashing import compute_event_hash, compute_state_hash, validate_hash_format
from archon.core.events.store import append_event, EventStore


def _cleanup(db):
    gc.collect()
    try:
        os.unlink(db)
    except PermissionError:
        pass


# ============================================================
# Strategy: generate valid SystemicEvent kwargs for round-trip
# ============================================================

hash64 = st.text(
    alphabet=st.sampled_from('abcdef0123456789'),
    min_size=64, max_size=64
)

sha256_hash = st.builds(lambda h: f"sha256:{h}", hash64)

genesis_parents = st.just(["_ROOT_"])

@st.composite
def event_data(draw):
    step = draw(st.integers(min_value=0, max_value=100000))
    return {
        "event_id": draw(st.from_regex(r"evt_sha256:[a-f0-9]{64}", fullmatch=True)),
        "event_version": "1.0",
        "timestamp": datetime.fromtimestamp(step, tz=timezone.utc),
        "step": step,
        "trace_id": draw(st.text(min_size=1, max_size=50, alphabet="abcdefghijklmnopqrstuvwxyz_0123456789")),
        "causal_parent_ids": draw(st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=5)),
        "agent_id": draw(st.text(min_size=1, max_size=20)),
        "action_type": draw(st.sampled_from(["TRANSFER", "TRADE", "LIQUIDATE", "MINT", "BURN", "FREEZE"])),
        "action_params": draw(st.dictionaries(
            st.text(min_size=1, max_size=10),
            st.one_of(st.integers(), st.floats(allow_nan=False, allow_infinity=False), st.text(max_size=20)),
            min_size=0, max_size=5
        )),
        "governance_decision": draw(st.sampled_from(["ALLOW", "DENY", "THROTTLE", "FREEZE", "SANDBOX"])),
        "policy_version": draw(st.text(min_size=1, max_size=20)),
        "policy_hash": draw(sha256_hash),
        "reason": draw(st.text(max_size=100)),
        "latency_ms": draw(st.integers(min_value=0, max_value=10000)),
        "risk_snapshot_ref": draw(st.one_of(st.none(), st.text(min_size=1, max_size=20))),
        "state_before_hash": draw(sha256_hash),
        "state_after_hash": draw(sha256_hash),
    }


# ============================================================
# Test 1: Deterministic hashes — same data → same hashes always
# ============================================================
@given(data=event_data())
def test_deterministic_hashes(data):
    """Property: identical event data always produces identical checksum."""
    e1 = SystemicEvent(**data)
    e2 = SystemicEvent(**data)
    assert e1.event_checksum == e2.event_checksum
    assert e1.event_id == e2.event_id


# ============================================================
# Test 2: Replay preparation consistency
# ============================================================
@given(data=event_data())
def test_replay_consistency(data):
    """Property: checksum computed via model == via hashing module == after round-trip."""
    event = SystemicEvent(**data)

    # Method 1: model's _compute_checksum
    chk1 = event._compute_checksum(event.model_dump(exclude={"event_checksum"}))

    # Method 2: compute_event_hash from hashing module
    d2 = event.model_dump()
    d2.pop("event_checksum")
    chk2 = compute_event_hash(d2)

    assert chk1 == chk2, f"checksum mismatch: model={chk1} hashing={chk2}"

    # Method 2b: compute_event_hash from mode='json' dump (critical for P2)
    d2b = event.model_dump(mode="json")
    d2b.pop("event_checksum")
    chk2b = compute_event_hash(d2b)
    assert chk1 == chk2b, f"checksum mismatch with mode=json: {chk1} vs {chk2b}"

    # Method 3: after JSON serialization round-trip
    json_str = event.model_dump_json()
    restored = SystemicEvent.model_validate_json(json_str)
    chk3 = restored._compute_checksum(restored.model_dump(exclude={"event_checksum"}))
    assert chk1 == chk3, f"checksum changed after JSON round-trip: {chk1} vs {chk3}"


# ============================================================
# Test 3: Serialization round-trip consistency
# ============================================================
@given(data=event_data())
def test_serialization_roundtrip(data):
    """Property: model_dump_json → model_validate_json preserves all fields."""
    original = SystemicEvent(**data)
    json_str = original.model_dump_json()
    restored = SystemicEvent.model_validate_json(json_str)

    for field in type(original).model_fields:
        orig_val = getattr(original, field)
        rest_val = getattr(restored, field)
        # Compare canonical JSON for complex types
        if isinstance(orig_val, (dict, list)):
            assert canonical_json(orig_val) == canonical_json(rest_val), \
                f"Field {field} changed after round-trip"
        else:
            assert orig_val == rest_val, \
                f"Field {field} changed after round-trip: {orig_val!r} != {rest_val!r}"


# ============================================================
# Test 4: Store round-trip — event survives SQLite
# ============================================================
@settings(deadline=None)
@given(data=event_data())
def test_store_roundtrip(data):
    """Property: events survive SQLite insertion and retrieval intact."""
    db = tempfile.mktemp(suffix=".sqlite")
    try:
        event = SystemicEvent(**data)
        store = EventStore(db)
        stored_id = store.append_event(event)
        assert stored_id == event.event_id

        retrieved = store.get_event_by_id(event.event_id)
        assert retrieved is not None

        # Compare all fields via canonical JSON of model_dump
        orig_dump = event.model_dump()
        retr_dump = retrieved.model_dump()
        assert canonical_json(orig_dump) == canonical_json(retr_dump), \
            "Event mutated after store round-trip"
    finally:
        _cleanup(db)


# ============================================================
# Test 5: Genesis event is deterministic
# ============================================================
def test_genesis_determinism():
    """Property: GenesisEvent is always identical."""
    g1 = GenesisEvent()
    g2 = GenesisEvent()
    assert g1.event_id == g2.event_id
    assert g1.event_checksum == g2.event_checksum
    assert g1.timestamp == g2.timestamp
    assert g1.causal_parent_ids == g2.causal_parent_ids


# ============================================================
# Test 6: canonical_json is idempotent for hash inputs
# ============================================================
@given(d=st.dictionaries(
    st.text(min_size=1, max_size=10),
    st.one_of(st.integers(), st.floats(allow_nan=False, allow_infinity=False),
              st.text(max_size=50), st.none(), st.booleans()),
    min_size=0, max_size=10
))
def test_canonical_json_idempotent(d):
    """Property: canonical_json is idempotent for any dict input."""
    c1 = canonical_json(d)
    c2 = canonical_json(json.loads(c1))
    assert c1 == c2, "canonical_json is not idempotent"


# ============================================================
# NEW HARDENING TESTS (P1-P7)
# ============================================================

# -----------------------------------------------------------
# Test 7: Negative zero normalization [P1]
# -----------------------------------------------------------
def test_negative_zero_normalization():
    """hash(-0.0) == hash(0.0)"""
    from archon.determinism import canonical_json, stable_hash, _prepare
    assert canonical_json({"x": -0.0}) == canonical_json({"x": 0.0})
    assert stable_hash({"x": -0.0}) == stable_hash({"x": 0.0})
    # Verify in nested structures
    assert canonical_json({"a": {"b": -0.0}}) == canonical_json({"a": {"b": 0.0}})
    assert canonical_json([-0.0, 0.0]) == canonical_json([0.0, 0.0])
    # Verify normalization is not lossy for non-zero
    assert canonical_json({"x": -1.5}) != canonical_json({"x": 1.5})
    assert canonical_json({"x": 3.14}) == canonical_json({"x": 3.14})


# -----------------------------------------------------------
# Test 8: Timestamp canonicalization [P2]
# -----------------------------------------------------------
@given(data=event_data())
def test_timestamp_canonicalization(data):
    """model_dump() checksum == model_dump(mode='json') checksum"""
    event = SystemicEvent(**data)
    chk_py = event._compute_checksum(event.model_dump(exclude={"event_checksum"}))
    chk_json = event._compute_checksum(event.model_dump(mode="json", exclude={"event_checksum"}))
    assert chk_py == chk_json, (
        f"checksum mismatch: model_dump={chk_py} vs mode=json={chk_json}"
    )


# -----------------------------------------------------------
# Test 9: Unicode normalization [P3]
# -----------------------------------------------------------
def test_unicode_normalization():
    """NFC hash == NFD hash"""
    import unicodedata
    nfc = unicodedata.normalize("NFC", "café")
    nfd = unicodedata.normalize("NFD", "café")
    # NFC and NFD are visually identical but byte-different
    assert nfc.encode("utf-8") != nfd.encode("utf-8"), "sanity check failed"
    # Hashes must be equal
    assert stable_hash({"name": nfc}) == stable_hash({"name": nfd}), \
        "NFC and NFD should produce same hash"
    # Dict keys also normalized
    assert stable_hash({nfc: 1}) == stable_hash({nfd: 1})


# -----------------------------------------------------------
# Test 10: NaN rejected [P5]
# -----------------------------------------------------------
def test_nan_rejected():
    """NaN raises DeterminismError"""
    from archon.determinism import DeterminismError
    for bad in [float("nan"), {"x": float("nan")}, [float("nan")]]:
        try:
            canonical_json(bad)
            assert False, f"Should have raised DeterminismError for {bad!r}"
        except DeterminismError:
            pass


# -----------------------------------------------------------
# Test 11: Inf rejected [P5]
# -----------------------------------------------------------
def test_inf_rejected():
    """Infinity raises DeterminismError"""
    from archon.determinism import DeterminismError
    for bad in [float("inf"), float("-inf"), {"x": float("inf")}, [float("-inf")]]:
        try:
            canonical_json(bad)
            assert False, f"Should have raised DeterminismError for {bad!r}"
        except DeterminismError:
            pass


# -----------------------------------------------------------
# Test 12: Causal parent ordering [P6]
# -----------------------------------------------------------
def test_causal_parent_ordering():
    """Different parent order → same event_id, checksum, and storage ordering"""
    import tempfile, gc
    proposed = {
        "agent_id": "a", "action_type": "X", "action_params": {},
        "step": 10, "trace_id": "t",
    }
    gov = {
        "decision": "ALLOW", "policy_version": "v1",
        "policy_hash": "sha256:" + "0" * 64, "reason": "r",
    }
    state = {}

    db1 = tempfile.mktemp(suffix=".sqlite")
    db2 = tempfile.mktemp(suffix=".sqlite")

    ev1 = append_event(
        proposed_action={**proposed, "causal_parent_ids": ["b", "a"]},
        governance_decision=gov, state_before=state, state_after=state,
        db_path=db1,
    )
    ev2 = append_event(
        proposed_action={**proposed, "causal_parent_ids": ["a", "b"]},
        governance_decision=gov, state_before=state, state_after=state,
        db_path=db2,
    )

    assert ev1.event_id == ev2.event_id, "event_id should be order-independent"
    assert ev1.event_checksum == ev2.event_checksum, "checksum should be order-independent"
    assert ev1.causal_parent_ids == ev2.causal_parent_ids == ["a", "b"], \
        "storage should be canonically sorted"

    gc.collect()
    for db in [db1, db2]:
        try:
            os.unlink(db)
        except PermissionError:
            pass


# -----------------------------------------------------------
# Test 13: Schema cache immutable [P4]
# -----------------------------------------------------------
def test_schema_cache_immutable():
    """Mutation attempts do not affect future loads"""
    from archon.core.events.validator import load_event_schema
    # Load schema twice — must be independent objects
    s1 = load_event_schema()
    s2 = load_event_schema()
    assert s1 is not s2, "each load must return a distinct copy"
    # Mutating s1 must not affect s2
    s1["required"] = ["FAKE"]
    s3 = load_event_schema()
    assert "FAKE" not in s3["required"], "mutation of one copy should not affect future loads"

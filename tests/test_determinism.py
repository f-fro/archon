"""
Tests for the determinism layer of Archon Observatory.
"""

import json
from archon.determinism import DeterministicRandom, canonical_json, stable_hash, LogicalClock


def test_deterministic_random():
    """Test that DeterministicRandom produces the same sequence given the same seed."""
    seed = 42
    rng1 = DeterministicRandom(seed)
    rng2 = DeterministicRandom(seed)

    # Generate a few random numbers from each
    seq1 = [rng1.random() for _ in range(5)]
    seq2 = [rng2.random() for _ in range(5)]

    assert seq1 == seq2, "DeterministicRandom should produce the same sequence with the same seed"

    # Test randint
    assert rng1.randint(0, 10) == rng2.randint(0, 10), "randint should be deterministic"

    # Test choice
    seq = ['a', 'b', 'c']
    assert rng1.choice(seq) == rng2.choice(seq), "choice should be deterministic"

    # Test shuffle
    list1 = [1, 2, 3, 4, 5]
    list2 = [1, 2, 3, 4, 5]
    rng1.shuffle(list1)
    rng2.shuffle(list2)
    assert list1 == list2, "shuffle should be deterministic"


def test_canonical_json():
    """Test that canonical_json produces deterministic output."""
    obj1 = {
        "b": 2,
        "a": 1,
        "c": [3, 2, 1],
        "d": {
            "z": 26,
            "a": 1
        }
    }
    obj2 = {
        "a": 1,
        "c": [3, 2, 1],
        "b": 2,
        "d": {
            "a": 1,
            "z": 26
        }
    }

    # Both objects are equivalent, so their canonical JSON should be identical
    json1 = canonical_json(obj1)
    json2 = canonical_json(obj2)

    assert json1 == json2, "canonical_json should produce the same output for equivalent objects"

    # Also test that it's valid JSON
    parsed1 = json.loads(json1)
    parsed2 = json.loads(json2)
    assert parsed1 == parsed2, "Parsed JSON should be equal"


def test_stable_hash():
    """Test that stable_hash produces deterministic output."""
    obj = {"a": 1, "b": 2}
    hash1 = stable_hash(obj)
    hash2 = stable_hash(obj)

    assert hash1 == hash2, "stable_hash should be deterministic"
    assert hash1.startswith("sha256:"), "stable_hash should return a sha256 hex digest"

    # Different objects should have different hashes (with very high probability)
    obj2 = {"a": 1, "b": 3}
    hash3 = stable_hash(obj2)
    assert hash1 != hash3, "Different objects should have different hashes"


def test_logical_clock():
    """Test that LogicalClock produces deterministic timestamps."""
    clock1 = LogicalClock(0.0)
    clock2 = LogicalClock(0.0)

    # Advance both by the same amount
    t1 = clock1.tick(1.5)
    t2 = clock2.tick(1.5)

    assert t1 == t2, "LogicalClock should advance deterministically"
    assert t1 == 1.5, "Time should advance by the tick amount"

    # Test isoformat
    time_str1 = clock1.isoformat()
    time_str2 = clock2.isoformat()
    assert time_str1 == time_str2, "isoformat should be deterministic"

    # Test reset
    clock1.reset(10.0)
    clock2.reset(10.0)
    assert clock1.time() == clock2.time(), "Reset should set time deterministically"
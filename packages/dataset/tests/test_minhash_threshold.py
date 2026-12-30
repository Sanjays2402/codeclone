"""Regression tests for threshold-aware MinHash candidate matching."""

import random

import pytest
from codeclone_dataset import dedupe
from codeclone_dataset.pairs import Pair


def _pair(i: int, code: str) -> Pair:
    return Pair(
        id=str(i),
        language="py",
        prefix="",
        completion=code,
        repo="example/app",
        commit_sha="0" * 40,
        path="a.py",
        author_email_hash="x",
    )


def _ids(pairs, threshold=0.85):
    return [p.id for p in dedupe.minhash_dedupe(pairs, threshold=threshold)]


def test_pairs_below_the_threshold_are_kept():
    rng = random.Random(1)

    def word() -> str:
        return "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=8))

    kept = total = 0
    for _ in range(40):
        shared = [word() for _ in range(30)]
        a = " ".join(shared + [word() for _ in range(9)])
        b = " ".join(shared + [word() for _ in range(9)])
        x, y = dedupe._shingles("\n" + a), dedupe._shingles("\n" + b)
        assert 0.5 < len(x & y) / len(x | y) < 0.75
        total += 2
        kept += len(_ids([_pair(1, a), _pair(2, b)]))
    # The MinHash estimate is probabilistic, but a shared band alone must not
    # discard substantially different training data.
    assert kept >= total * 0.9, f"kept only {kept} of {total}"


def test_threshold_changes_decision_for_same_candidates(monkeypatch):
    # Fourteen identical bands, 56 of the 64 entries equal: estimate 0.875.
    a = tuple(range(64))
    b = a[:56] + tuple(range(100, 108))
    pairs = [_pair(1, "first"), _pair(2, "second")]

    for threshold, expected in [(0.9, ["1", "2"]), (0.85, ["1"])]:
        sigs = iter([a, b])
        monkeypatch.setattr(dedupe, "_minhash", lambda _, signatures=sigs: next(signatures))
        assert _ids(pairs, threshold) == expected


def test_all_retained_candidates_in_a_shared_band_are_compared(monkeypatch):
    # A and B share their first band, but are not near-duplicates.
    # C is identical to B, so considering only A misses that duplicate.
    a = tuple(range(64))
    b = a[:4] + tuple(range(100, 160))
    c = b
    sigs = iter([a, b, c])
    monkeypatch.setattr(dedupe, "_minhash", lambda _, signatures=sigs: next(signatures))
    assert _ids([_pair(1, "first"), _pair(2, "second"), _pair(3, "third")]) == ["1", "2"]


def test_identical_pairs_are_dropped_and_order_is_stable():
    pairs = [
        _pair(1, "def foo(): return 1"),
        _pair(2, "def foo(): return 1"),
        _pair(3, "class Bar: pass"),
    ]
    assert _ids(pairs) == _ids(pairs) == ["1", "3"]


@pytest.mark.parametrize("threshold", [-0.01, 1.01, float("nan")])
def test_invalid_threshold_is_rejected(threshold):
    with pytest.raises(ValueError, match="threshold"):
        _ids([_pair(1, "code")], threshold)

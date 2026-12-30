"""Deduplication: exact-hash and a small MinHash-LSH near-dup pass."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator

from .pairs import Pair

_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    return _WS_RE.sub(" ", text.strip())


def exact_dedupe(pairs: Iterable[Pair]) -> Iterator[Pair]:
    """Drop pairs whose (prefix, completion) hash collides with a previous one."""
    seen: set[str] = set()
    for p in pairs:
        h = hashlib.sha1(
            (_normalize(p.prefix) + "\x00" + _normalize(p.completion)).encode("utf-8")
        ).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        yield p


# ---------------- minhash ----------------

_SHINGLE = 5


def _shingles(text: str, k: int = _SHINGLE) -> set[str]:
    t = _normalize(text)
    if len(t) <= k:
        return {t}
    return {t[i : i + k] for i in range(len(t) - k + 1)}


def _hash64(s: str, seed: int) -> int:
    h = hashlib.blake2b(s.encode("utf-8"), digest_size=8, person=seed.to_bytes(8, "little"))
    return int.from_bytes(h.digest(), "little")


def _minhash(shingles: set[str], num_perm: int = 64) -> tuple[int, ...]:
    if not shingles:
        return tuple(0 for _ in range(num_perm))
    sigs = [min(_hash64(s, seed) for s in shingles) for seed in range(num_perm)]
    return tuple(sigs)


def _bands(sig: tuple[int, ...], bands: int = 16) -> list[tuple[int, tuple[int, ...]]]:
    rows = len(sig) // bands
    return [(b, sig[b * rows : (b + 1) * rows]) for b in range(bands)]


def minhash_dedupe(pairs: Iterable[Pair], threshold: float = 0.85) -> Iterator[Pair]:
    """Drop near-duplicates by MinHash-LSH, keeping the first retained match.

    Shared bands identify candidates; their full signature agreement estimates
    shingle Jaccard similarity. The threshold (0 to 1) applies to that estimate,
    not exact Jaccard similarity. Candidate lookup and the estimate are both
    probabilistic.
    """
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between 0 and 1")
    buckets: dict[tuple[int, tuple[int, ...]], list[int]] = {}
    signatures: list[tuple[int, ...]] = []
    items: list[Pair] = []
    for p in pairs:
        text = p.prefix + "\n" + p.completion
        sig = _minhash(_shingles(text))
        bands = _bands(sig)
        # A retained signature may share several bands with this pair; compare it once.
        candidates = {i for key in bands for i in buckets.get(key, [])}
        if any(
            sum(a == b for a, b in zip(sig, signatures[i], strict=True)) / len(sig) >= threshold
            for i in candidates
        ):
            continue
        i = len(signatures)
        signatures.append(sig)
        items.append(p)
        for key in bands:
            buckets.setdefault(key, []).append(i)
    yield from items

"""Regression tests for pruning expired cached responses during writes."""

import json

from codeclone_serve import idempotency
from codeclone_serve.idempotency import IdempotencyStore, ReplayHit


def test_expired_entries_are_removed(tmp_path, monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr(idempotency.time, "time", lambda: now)
    path = tmp_path / "keys.json"
    store = IdempotencyStore(path, ttl_seconds=60)
    for i in range(100):
        store.store("acme", f"key-{i}", "f", status=200, body={"text": "x" * 1000}, headers={})

    now += 3600
    store.store("acme", "new", "f", status=200, body={}, headers={})
    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["acme:new"]


def test_store_keeps_valid_entries_across_tenants(tmp_path, monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr(idempotency.time, "time", lambda: now)
    path = tmp_path / "keys.json"
    store = IdempotencyStore(path, ttl_seconds=60)
    store.store("acme", "expired", "f", status=200, body={}, headers={})
    now += 1
    store.store("globex", "valid", "f", status=200, body={"ok": True}, headers={})
    now += 60
    store.store("acme", "new", "f", status=200, body={}, headers={})

    assert set(json.loads(path.read_text(encoding="utf-8"))) == {"globex:valid", "acme:new"}
    result = store.lookup("globex", "valid", "f")
    assert isinstance(result, ReplayHit)
    assert result.response.body == {"ok": True}


def test_store_discards_malformed_timestamps(tmp_path, monkeypatch):
    monkeypatch.setattr(idempotency.time, "time", lambda: 1_000_000.0)
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({
        "acme:missing": {},
        "acme:broken": {"created_at": "not-a-timestamp"},
        "acme:nonfinite": {"created_at": "NaN"},
        "acme:null": {"created_at": None},
        "acme:invalid-entry": None,
    }), encoding="utf-8")
    store = IdempotencyStore(path, ttl_seconds=60)
    store.store("acme", "new", "f", status=200, body={}, headers={})
    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["acme:new"]


def test_lookup_evicts_malformed_timestamp(tmp_path, monkeypatch):
    monkeypatch.setattr(idempotency.time, "time", lambda: 1_000_000.0)
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"acme:broken": {"created_at": "not-a-timestamp"}}), encoding="utf-8")
    store = IdempotencyStore(path, ttl_seconds=60)
    assert store.lookup("acme", "broken", "f") is None
    assert json.loads(path.read_text(encoding="utf-8")) == {}

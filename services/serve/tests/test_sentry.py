"""Tests for the Sentry error tracking integration."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from codeclone_config.settings import Settings
from codeclone_serve import sentry as sentry_mod


@pytest.fixture(autouse=True)
def _reset_sentry_state():
    sentry_mod._reset_for_tests()
    yield
    sentry_mod._reset_for_tests()


def _settings(**overrides) -> Settings:
    base = {
        "SENTRY_DSN": None,
        "SENTRY_ENVIRONMENT": "test",
        "SENTRY_TRACES_SAMPLE_RATE": 0.0,
    }
    base.update(overrides)
    # Settings reads from kwargs via aliases.
    return Settings(**{k: v for k, v in base.items() if v is not None})


def test_init_noop_when_dsn_missing():
    s = _settings()
    assert sentry_mod.init_sentry(s) is False
    assert sentry_mod.is_initialized() is False


def test_init_calls_sdk_when_dsn_present():
    s = _settings(SENTRY_DSN="https://public@o0.ingest.sentry.io/0")
    with patch("sentry_sdk.init") as mock_init, patch("sentry_sdk.set_tag"):
        ok = sentry_mod.init_sentry(s)
    assert ok is True
    assert sentry_mod.is_initialized() is True
    assert mock_init.called
    kwargs = mock_init.call_args.kwargs
    assert kwargs["dsn"] == "https://public@o0.ingest.sentry.io/0"
    assert kwargs["environment"] == "test"
    assert kwargs["traces_sample_rate"] == 0.0
    assert callable(kwargs["before_send"])


@pytest.mark.parametrize("send_pii", [False, True])
def test_real_sdk_initialization_without_network(send_pii):
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    class OfflineTransport(sentry_sdk.Transport):
        def capture_envelope(self, envelope):
            pass

    settings = _settings(
        SENTRY_DSN="https://public@example.invalid/1",
        SENTRY_SEND_DEFAULT_PII=send_pii,
    )
    real_init = sentry_sdk.init

    def init_locally(**kwargs):
        return real_init(**kwargs, transport=OfflineTransport)

    original_client = sentry_sdk.Scope.get_global_scope().client
    try:
        with sentry_sdk.isolation_scope(), patch("sentry_sdk.init", side_effect=init_locally):
            assert sentry_mod.init_sentry(settings) is True
        assert sentry_mod.is_initialized() is True
        client = sentry_sdk.get_client()
        assert isinstance(client.transport, OfflineTransport)
        assert client.options["before_send"] is sentry_mod._scrub_event
        assert client.get_integration(StarletteIntegration) is not None
        assert client.get_integration(FastApiIntegration) is not None
        if sentry_sdk.VERSION.startswith("2."):
            assert client.options["send_default_pii"] is send_pii
            assert client.get_integration(StarletteIntegration).transaction_style == "endpoint"
            assert client.get_integration(FastApiIntegration).transaction_style == "endpoint"
        else:
            collection = client.options["data_collection"]
            assert collection["user_info"] is send_pii
            assert collection["cookies"]["mode"] == ("denylist" if send_pii else "off")
            assert collection["gen_ai"] == {"inputs": send_pii, "outputs": send_pii}
            assert collection["mcp"] == {"inputs": False, "outputs": False}
            assert collection["http_bodies"] == ["incoming_request"]
            terms = collection["http_headers"]["request"]["terms"]
            assert "cookie" in terms
            assert ("forwarded" in terms) is not send_pii
            assert collection["graphql"] == {"document": send_pii, "variables": send_pii}
            assert collection["database_query_data"] is send_pii
            assert collection["queues"] is send_pii
    finally:
        client = sentry_sdk.get_client()
        if client is not original_client:
            client.close(timeout=0)
        sentry_sdk.Scope.get_global_scope().set_client(original_client)


def test_init_is_idempotent():
    s = _settings(SENTRY_DSN="https://public@o0.ingest.sentry.io/0")
    with patch("sentry_sdk.init") as mock_init, patch("sentry_sdk.set_tag"):
        sentry_mod.init_sentry(s)
        sentry_mod.init_sentry(s)
    assert mock_init.call_count == 1


def test_before_send_redacts_auth_dict():
    event = {
        "request": {
            "headers": {
                "Authorization": "Bearer sk-secret",
                "User-Agent": "pytest",
            }
        }
    }
    out = sentry_mod._scrub_event(event, {})
    assert out is not None
    assert out["request"]["headers"]["Authorization"] == "[redacted]"
    assert out["request"]["headers"]["User-Agent"] == "pytest"


def test_before_send_redacts_auth_list():
    event = {
        "request": {
            "headers": [
                ["Authorization", "Bearer sk-secret"],
                ["X-Api-Key", "another-secret"],
                ["Accept", "application/json"],
            ]
        }
    }
    out = sentry_mod._scrub_event(event, {})
    assert out is not None
    headers = out["request"]["headers"]
    assert headers[0] == ["Authorization", "[redacted]"]
    assert headers[1] == ["X-Api-Key", "[redacted]"]
    assert headers[2] == ["Accept", "application/json"]


def test_init_rejects_invalid_sample_rate():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _settings(SENTRY_TRACES_SAMPLE_RATE=2.5)


def test_init_returns_false_when_sdk_missing(monkeypatch):
    s = _settings(SENTRY_DSN="https://public@o0.ingest.sentry.io/0")
    # Force the import inside init_sentry to fail.
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("sentry_sdk"):
            raise ImportError("simulated missing dep")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    assert sentry_mod.init_sentry(s) is False
    assert sentry_mod.is_initialized() is False


def test_healthz_reports_sentry_flag():
    # When no DSN is configured, /healthz reports sentry=false.
    from codeclone_serve.app import create_app
    from fastapi.testclient import TestClient

    app = create_app(model_dir=None, model_name="codeclone-test")
    client = TestClient(app)
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["sentry"] is False

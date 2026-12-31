"""Keep inference off the event loop and serialize access to a single handle."""

import asyncio
import threading

import httpx
import pytest
from codeclone_config.settings import reset_settings_cache
from codeclone_serve.app import create_app
from codeclone_serve.model_handle import MockHandle

# SSE 2.x shares its shutdown event across requests on a server loop.
pytestmark = pytest.mark.asyncio(loop_scope="module")

TEXT = "/v1/completions"
CHAT = "/v1/chat/completions"


@pytest.fixture
async def client(monkeypatch, tmp_path):
    monkeypatch.setenv("CODECLONE_API_KEY", "")
    monkeypatch.setenv("CODECLONE_API_KEYS", "sk-test:infer@acme")
    monkeypatch.setenv("CODECLONE_RATELIMIT_ENABLED", "false")
    monkeypatch.setenv("CODECLONE_QUOTA_ENABLED", "false")
    monkeypatch.setenv("CODECLONE_AUDIT_LOG_ENABLED", "false")
    monkeypatch.setenv("CODECLONE_IDEMPOTENCY_ENABLED", "true")
    monkeypatch.setenv("CODECLONE_IDEMPOTENCY_STATE_PATH", str(tmp_path / "keys.json"))
    reset_settings_cache()
    try:
        transport = httpx.ASGITransport(app=create_app(model_name="test"))
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"Authorization": "Bearer sk-test"}
        ) as connection:
            yield connection
    finally:
        reset_settings_cache()


def _post(client, path=TEXT, *, stream=False, key=None):
    body = {"model": "test", "stream": stream, "max_tokens": 4}
    if path == TEXT:
        body["prompt"] = "hello"
    else:
        body["messages"] = [{"role": "user", "content": "hello"}]
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(path, json=body, headers=headers)


@pytest.fixture
def busy_model(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    calls = []

    def generate(self, prompt, **kwargs):
        calls.append(prompt)
        started.set()
        release.wait(2)  # A blocked event loop must fail the test, not hang it.
        return "done"

    def pieces(self, prompt, **kwargs):
        yield generate(self, prompt, **kwargs)

    monkeypatch.setattr(MockHandle, "generate", generate)
    monkeypatch.setattr(MockHandle, "stream", pieces)
    return started, release, calls


@pytest.mark.parametrize("path", [TEXT, CHAT])
@pytest.mark.parametrize("stream", [False, True])
async def test_health_and_serialization(client, busy_model, path, stream):
    started, release, calls = busy_model
    first = asyncio.create_task(_post(client, path, stream=stream))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        second = asyncio.create_task(_post(client, CHAT if path == TEXT else TEXT))
        health = await client.get("/healthz")
        still_generating = not first.done()
        started_calls = len(calls)
    finally:
        release.set()
    result, other = await asyncio.gather(first, second)
    assert health.status_code == 200
    assert still_generating
    assert started_calls == 1
    assert result.status_code == other.status_code == 200
    assert len(calls) == 2
    assert "done" in result.text
    if stream:
        assert "[DONE]" in result.text


@pytest.mark.parametrize("path", [TEXT, CHAT])
async def test_identical_retries_generate_once(client, monkeypatch, path):
    calls = []

    def generate(self, prompt, **kwargs):
        calls.append(prompt)
        return "done"

    monkeypatch.setattr(MockHandle, "generate", generate)
    results = await asyncio.gather(*(_post(client, path, key="retry") for _ in range(4)))
    assert len(calls) == 1
    assert all(r.status_code == 200 and r.json() == results[0].json() for r in results)
    assert sum(r.headers.get("Idempotency-Replayed") == "true" for r in results) == 3


@pytest.mark.parametrize("stream", [False, True])
async def test_cancel_during_generation_does_not_overlap_or_strand_slot(client, busy_model, stream):
    started, release, calls = busy_model
    active = asyncio.create_task(_post(client, stream=stream))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        active.cancel()
        queued = asyncio.create_task(_post(client, CHAT))
        await asyncio.sleep(0.05)
        started_calls = len(calls)
    finally:
        release.set()
    assert (await asyncio.wait_for(queued, 2)).status_code == 200
    with pytest.raises(asyncio.CancelledError):
        await active
    assert started_calls == 1
    assert len(calls) == 2

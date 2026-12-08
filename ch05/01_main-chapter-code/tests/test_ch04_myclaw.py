"""Smoke tests for chapter 4: the gateway. Everything runs offline:
providers are stubs, embeddings are faked, and HTTP/WebSocket traffic
goes through Starlette's TestClient."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from myclaw import config  # noqa: E402
from myclaw.gateway import (  # noqa: E402
    GatewayConfig,
    Hub,
    create_app,
    load_config,
    parse_config,
    watch_config,
)
from myclaw.memory import MemoryStore, Workspace  # noqa: E402
from myclaw.providers import (  # noqa: E402
    LLMProvider,
    LLMResponse,
    ToolCall,
    Usage,
)
from myclaw.sessions import SessionStore  # noqa: E402

TOKEN = "t0k3n-for-tests"


class StubProvider(LLMProvider):
    """Scripted provider. Each generate() pops the next scripted
    item: a string becomes a text reply, a ToolCall becomes a
    function-call turn. Tracks concurrency for the queue tests."""

    def __init__(self, script=None, delay=0.0):
        self.script = list(script or ["stub reply"])
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.calls = 0
        self.model = "stub-model"

    def generate(self, messages, tools=None, system=None):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        item = (
            self.script.pop(0)
            if len(self.script) > 1
            else self.script[0]
        )
        self.active -= 1
        if isinstance(item, ToolCall):
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [item],
            }
            return LLMResponse(
                text="",
                tool_calls=[item],
                message=message,
                usage=Usage(prompt=10, output=5, total=15),
                finish_reason="STOP",
                latency_s=0.0,
                model=self.model,
            )
        return LLMResponse(
            text=item,
            tool_calls=[],
            message={"role": "assistant", "content": item},
            usage=Usage(prompt=10, output=5, total=15),
            finish_reason="STOP",
            latency_s=0.0,
            model=self.model,
        )


def fake_embed(text: str) -> list[float]:
    vec = [0.0] * config.EMBED_DIM
    lower = text.lower()
    for i in range(len(lower) - 2):
        vec[hash(lower[i : i + 3]) % config.EMBED_DIM] += 1.0
    norm = sum(v * v for v in vec) ** 0.5 or 1.0
    return [v / norm for v in vec]


def make_hub(tmp_path, provider=None, summarizer=None):
    provider = provider or StubProvider()
    return Hub(
        GatewayConfig(token=TOKEN, model="stub-model"),
        store=SessionStore(tmp_path / "sessions"),
        workspace=Workspace(tmp_path / "workspace"),
        provider_factory=lambda model: provider,
        summarizer=summarizer or StubProvider(["summary"]),
        memory_factory=lambda: MemoryStore(
            tmp_path / "memory.sqlite", embed_fn=fake_embed
        ),
    )


def make_client(tmp_path, provider=None):
    hub = make_hub(tmp_path, provider=provider)
    app = create_app(tmp_path / "config.json", hub=hub)
    return TestClient(app), hub


def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


# ---------------------------------------------------------- config


def test_config_rejects_unknown_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"token": "x", "prot": 9999}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        parse_config(path)


def test_invalid_config_exits_78(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"port": 1}), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        load_config(path)
    assert exc.value.code == 78


def test_hot_reload_applies_model_and_skips_invalid(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"token": TOKEN, "model": "m-one"}),
        encoding="utf-8",
    )
    hub = Hub(
        parse_config(path),
        store=SessionStore(tmp_path / "sessions"),
        workspace=Workspace(tmp_path / "workspace"),
        provider_factory=lambda model: StubProvider(),
        summarizer=StubProvider(),
        memory_factory=lambda: MemoryStore(
            tmp_path / "memory.sqlite", embed_fn=fake_embed
        ),
    )

    async def scenario():
        task = asyncio.create_task(
            watch_config(hub, path, interval=0.05)
        )
        await asyncio.sleep(0.1)
        path.write_text(
            json.dumps({"token": TOKEN, "model": "m-two"}),
            encoding="utf-8",
        )
        os.utime(path, (time.time() + 2, time.time() + 2))
        await asyncio.sleep(0.4)
        assert hub.cfg.model == "m-two"
        path.write_text(
            json.dumps({"token": TOKEN, "wrong": 1}),
            encoding="utf-8",
        )
        os.utime(path, (time.time() + 4, time.time() + 4))
        await asyncio.sleep(0.4)
        assert hub.cfg.model == "m-two"
        task.cancel()

    asyncio.run(scenario())


# ------------------------------------------------------------ auth


def test_rest_requires_bearer_token(tmp_path):
    client, _ = make_client(tmp_path)
    assert client.get("/api/sessions").status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert (
        client.get("/api/sessions", headers=bad).status_code
        == 401
    )
    assert (
        client.get(
            "/api/sessions", headers=auth()
        ).status_code
        == 200
    )


def test_healthz_needs_no_token(tmp_path):
    client, _ = make_client(tmp_path)
    assert client.get("/healthz").json() == {"ok": True}


def test_ws_rejects_bad_first_frame(tmp_path):
    client, _ = make_client(tmp_path)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "message", "text": "hi"})
        frame = ws.receive_json()
        assert frame["type"] == "error"
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "connect", "token": "wrong"})
        frame = ws.receive_json()
        assert frame["type"] == "error"


# -------------------------------------------------------- protocol


def test_ws_roundtrip_and_tool_events(tmp_path):
    target = tmp_path / "note.txt"
    target.write_text("walnut", encoding="utf-8")
    provider = StubProvider(
        [
            ToolCall(
                name="read_file",
                args={"path": str(target)},
                id="c1",
            ),
            "the file says walnut",
        ]
    )
    client, _ = make_client(tmp_path, provider=provider)
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "connect", "token": TOKEN})
        hello = ws.receive_json()
        assert hello["type"] == "connect" and hello["ok"]
        assert hello["session"] == "agent:main:main"
        ws.send_json({"type": "message", "text": "read it"})
        frames = [ws.receive_json() for _ in range(3)]
    kinds = [(f["type"], f.get("event")) for f in frames]
    assert kinds == [
        ("tool_event", "call"),
        ("tool_event", "result"),
        ("response", None),
    ]
    assert frames[2]["text"] == "the file says walnut"


def test_rest_message_roundtrip_and_history(tmp_path):
    client, hub = make_client(tmp_path)
    reply = client.post(
        "/api/message",
        headers=auth(),
        json={"text": "hello"},
    ).json()
    assert reply["text"] == "stub reply"
    assert reply["silent"] is False
    listing = client.get(
        "/api/sessions", headers=auth()
    ).json()
    assert listing[0]["key"] == "agent:main:main"
    history = client.get(
        "/api/sessions/agent:main:main/history",
        headers=auth(),
    ).json()
    assert history == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "stub reply"},
    ]


def test_delete_session_archives_and_resets(tmp_path):
    client, hub = make_client(tmp_path)
    client.post(
        "/api/message", headers=auth(), json={"text": "hi"}
    )
    before = hub.store.mapping()["agent:main:main"]
    reset = client.delete(
        "/api/sessions/agent:main:main", headers=auth()
    ).json()
    assert reset["new_id"] != before
    assert hub.store.path(before).exists()


def test_silent_reply_is_suppressed_at_delivery(tmp_path):
    provider = StubProvider(["NO_REPLY"])
    client, _ = make_client(tmp_path, provider=provider)
    reply = client.post(
        "/api/message",
        headers=auth(),
        json={"text": "flush now"},
    ).json()
    assert reply["silent"] is True
    assert reply["text"] is None


# ----------------------------------------------- queue and workers


def test_same_session_turns_serialize(tmp_path):
    provider = StubProvider(delay=0.15)

    async def scenario():
        hub = make_hub(tmp_path, provider=provider)
        runtime = hub.runtime("agent:main:main")
        first = hub.submit(runtime, "one")
        second = hub.submit(runtime, "two")
        await asyncio.gather(first.future, second.future)
        assert provider.max_active == 1

    asyncio.run(scenario())


def test_different_sessions_run_in_parallel(tmp_path):
    provider = StubProvider(delay=0.3)

    async def scenario():
        hub = make_hub(tmp_path, provider=provider)
        one = hub.runtime("agent:main:dm:alice")
        two = hub.runtime("agent:main:dm:bob")
        t1 = hub.submit(one, "hi")
        t2 = hub.submit(two, "hi")
        await asyncio.gather(t1.future, t2.future)
        assert provider.max_active == 2

    asyncio.run(scenario())


def test_busy_session_message_is_steered(tmp_path):
    provider = StubProvider(delay=0.3)

    async def scenario():
        hub = make_hub(tmp_path, provider=provider)
        runtime = hub.runtime("agent:main:main")
        first = hub.submit(runtime, "one")
        while not runtime.busy:
            await asyncio.sleep(0.01)
        steered = hub.submit(runtime, "and also this")
        assert steered is None
        await first.future
        return runtime

    asyncio.run(scenario())


def test_missed_steer_becomes_followup_turn(tmp_path):
    """A steer that lands after the run's last model call must not
    be dropped: the worker drains it as its own turn."""
    provider = StubProvider(delay=0.3)

    async def scenario():
        hub = make_hub(tmp_path, provider=provider)
        runtime = hub.runtime("agent:main:main")
        first = hub.submit(runtime, "one")
        while provider.active == 0:
            await asyncio.sleep(0.01)
        hub.submit(runtime, "late steer")
        await first.future
        while runtime.busy or not runtime.queue.empty():
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        texts = [
            m["content"]
            for m in runtime.session.messages
            if m["role"] == "user"
        ]
        assert "late steer" in texts
        assert provider.calls == 2

    asyncio.run(scenario())


def test_delete_answers_a_caller_waiting_on_the_session(tmp_path):
    async def scenario():
        hub = make_hub(
            tmp_path, provider=StubProvider(["slow"], delay=0.5)
        )
        key = "agent:main:main"
        runtime = hub.runtime(key)
        running = hub.submit(runtime, "first")
        await asyncio.sleep(0.1)
        assert runtime.busy
        hub.drop(key)
        answer = await asyncio.wait_for(running.future, timeout=2)
        assert answer == {"session": key, "reset": True}
        await asyncio.sleep(0.6)

    asyncio.run(scenario())


def test_delete_answers_turns_still_in_the_queue(tmp_path):
    async def scenario():
        hub = make_hub(tmp_path)
        key = "agent:main:main"
        runtime = hub.runtime(key)
        first = hub.submit(runtime, "one")
        second = hub.submit(runtime, "two")
        hub.drop(key)
        for turn in (first, second):
            answer = await asyncio.wait_for(turn.future, timeout=2)
            assert answer == {"session": key, "reset": True}

    asyncio.run(scenario())

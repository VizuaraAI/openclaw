"""Offline tests for chapter 5: channels, media, and MCP.

No network and no keys: Telegram is a fake Bot API on a local HTTP
server, Discord is tested at the adapter boundary with fake message
objects, and MCP runs against real subprocesses (the calendar server
and a small legacy fake written into tmp_path).
"""

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from myclaw import config  # noqa: E402
from myclaw.channels import start_channels  # noqa: E402
from myclaw.channels.base import (  # noqa: E402
    ChannelWatcher,
    Media,
    NormalizedMessage,
    split_text,
)
from myclaw.channels.discord_adapter import DiscordAdapter  # noqa: E402
from myclaw.channels.telegram import (  # noqa: E402
    TelegramAdapter,
    TelegramError,
)
from myclaw.gateway import (  # noqa: E402
    ChannelConfig,
    GatewayConfig,
    Hub,
    MCPServerConfig,
)
from myclaw.mcp import MCPHost  # noqa: E402
from myclaw.mcp_server import respond  # noqa: E402
from myclaw.memory import MemoryStore, Workspace  # noqa: E402
from myclaw.providers import (  # noqa: E402
    GeminiProvider,
    LLMProvider,
    LLMResponse,
    ToolCall,
    Usage,
)
from myclaw.sessions import SessionStore  # noqa: E402
from myclaw.tools import ToolRegistry  # noqa: E402

TOKEN = "123456:SECRET-test-token"
OWNER = 111


class StubProvider(LLMProvider):
    """Always answers with the same text."""

    def __init__(self, reply="pong"):
        self.reply = reply
        self.model = "stub-model"

    def generate(self, messages, tools=None, system=None):
        return LLMResponse(
            text=self.reply,
            tool_calls=[],
            message={"role": "assistant", "content": self.reply},
            usage=Usage(prompt=10, output=5, total=15),
            finish_reason="STOP",
            latency_s=0.0,
            model=self.model,
        )


def fake_embed(text):
    return [1.0] + [0.0] * (config.EMBED_DIM - 1)


def make_hub(tmp_path, reply="pong", **channels):
    provider = StubProvider(reply)
    cfg = GatewayConfig(token="t", model="stub-model", **channels)
    return Hub(
        cfg,
        store=SessionStore(tmp_path / "sessions"),
        workspace=Workspace(tmp_path / "workspace"),
        provider_factory=lambda model: provider,
        summarizer=StubProvider("summary"),
        memory_factory=lambda: MemoryStore(
            tmp_path / "memory.sqlite", embed_fn=fake_embed
        ),
    )


async def wait_for(condition, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        await asyncio.sleep(0.05)
    return False


# ----------------------------------------------------------- splitting


def test_split_text_prefers_paragraphs_and_respects_limit():
    text = ("a" * 30 + "\n\n") * 5 + "b" * 50
    pieces = split_text(text, 70)
    assert all(len(p) <= 70 for p in pieces)
    assert "".join(pieces).replace("\n", "") == text.replace("\n", "")
    assert split_text("short", 70) == ["short"]
    assert all(len(p) <= 10 for p in split_text("x" * 35, 10))
    code = "def f():\n\n    return 1"
    assert split_text(code, 12) == ["def f():", "    return 1"]
    assert all(p.strip() for p in split_text("a" * 8 + "\n\n   \n\n", 10))


# ----------------------------------------------- access and sessions


def test_session_for_covers_main_per_peer_and_channel(tmp_path):
    hub = make_hub(
        tmp_path,
        telegram=ChannelConfig(owners=[OWNER], allow_from=[222]),
    )
    adapter = TelegramAdapter(hub, TOKEN, print, api="http://x")

    def msg(sender, chat, is_dm):
        return NormalizedMessage("telegram", sender, chat, "hi", is_dm)

    assert adapter.session_for(msg("111", "111", True)) == "agent:main:main"
    assert adapter.session_for(msg("222", "222", True)) == (
        "agent:main:dm:222"
    )
    assert adapter.session_for(msg("111", "-5", False)) == (
        "agent:main:telegram:-5:dm:111"
    )
    assert adapter.allowed("222") and not adapter.allowed("333")


# ------------------------------------------------- fake Telegram API


class FakeTelegram:
    """A local stand-in for api.telegram.org, one test at a time."""

    def __init__(self):
        self.updates = []
        self.sent = []
        self.actions = []
        self.fail_with = None
        self.download_status = 200
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                method = self.path.rsplit("/", 1)[-1]
                self.reply(fake.answer(method, body))

            def do_GET(self):
                self.send_response(fake.download_status)
                self.end_headers()
                self.wfile.write(b"OggS-fake-audio")

            def reply(self, data):
                raw = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def answer(self, method, body):
        if self.fail_with:
            return {"ok": False, "error_code": 409,
                    "description": self.fail_with}
        if method == "getUpdates":
            offset = body.get("offset") or 0
            pending = [u for u in self.updates if u["update_id"] >= offset]
            if not pending:
                time.sleep(0.05)
            return {"ok": True, "result": pending}
        if method == "sendMessage":
            self.sent.append((body["chat_id"], body["text"]))
        if method == "sendChatAction":
            self.actions.append(body["action"])
        if method == "getFile":
            return {"ok": True, "result": {"file_path": "voice/f.oga"}}
        return {"ok": True, "result": True}

    def close(self):
        self.server.shutdown()


def update(uid, sender, text):
    return {
        "update_id": uid,
        "message": {
            "message_id": uid,
            "from": {"id": sender},
            "chat": {"id": sender, "type": "private"},
            "text": text,
        },
    }


def test_telegram_round_trip_stranger_and_chunks(tmp_path):
    fake = FakeTelegram()
    logs = []

    async def run():
        hub = make_hub(
            tmp_path, reply="x" * 9000,
            telegram=ChannelConfig(owners=[OWNER]),
        )
        adapter = TelegramAdapter(hub, TOKEN, logs.append, api=fake.url)
        await adapter.start()
        fake.updates.append(update(1, 999, "let me in"))
        fake.updates.append(update(2, OWNER, "write a lot"))
        assert await wait_for(lambda: len(fake.sent) == 3)
        assert "agent:main:main" in hub.runtimes
        await adapter.stop()

    try:
        asyncio.run(run())
    finally:
        fake.close()
    assert [len(t) for _, t in fake.sent] == [4000, 4000, 1000]
    assert all(chat == OWNER for chat, _ in fake.sent)
    assert "typing" in fake.actions
    assert any("ignored 999" in line for line in logs)


def test_token_never_appears_in_logs_or_errors(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeTelegram()
    fake.fail_with = f"Conflict: terminated by other getUpdates {TOKEN}"
    logs = []

    async def run():
        hub = make_hub(tmp_path, telegram=ChannelConfig(owners=[OWNER]))
        adapter = TelegramAdapter(hub, TOKEN, logs.append, api=fake.url)
        for api in (fake.url, "http://127.0.0.1:9"):
            adapter.api = api
            try:
                await adapter.call("getUpdates", timeout=0)
            except TelegramError as exc:
                logs.append(str(exc))
        await adapter.client.aclose()

    try:
        asyncio.run(run())
    finally:
        fake.close()
    assert len(logs) == 2
    assert all(TOKEN not in line for line in logs)
    assert "<TOKEN>" in logs[0]
    assert TOKEN not in caplog.text


def test_silent_turn_is_never_sent_to_the_chat(tmp_path):
    from myclaw.sessions import SILENT_REPLY

    fake = FakeTelegram()

    async def run():
        hub = make_hub(tmp_path, reply=SILENT_REPLY,
                       telegram=ChannelConfig(owners=[OWNER]))
        adapter = TelegramAdapter(hub, TOKEN, lambda line: None,
                                  api=fake.url)
        await adapter.start()
        fake.updates.append(update(1, OWNER, "nothing to say"))
        runtime = await asyncio.wait_for(
            _until_runtime(hub, "agent:main:main"), 10
        )
        await wait_for(lambda: not runtime.busy and runtime.queue.empty()
                       and runtime.session.messages)
        await asyncio.sleep(0.3)
        await adapter.stop()

    try:
        asyncio.run(run())
    finally:
        fake.close()
    assert fake.sent == []


async def _until_runtime(hub, key):
    while key not in hub.runtimes:
        await asyncio.sleep(0.05)
    return hub.runtimes[key]


# ----------------------------------------------------- reply routing


def test_watcher_forwards_only_its_own_origin(tmp_path):
    sent = []

    class Recorder:
        name = "telegram"

        async def send_text(self, chat, text, frame):
            sent.append((chat, text))

        def log(self, line):
            pass

    async def run():
        watcher = ChannelWatcher(Recorder(), "111", "telegram:111")
        await watcher.send_json({"type": "response", "origin": "web",
                                 "text": "for the browser"})
        await watcher.send_json({"type": "response",
                                 "origin": "telegram:111",
                                 "text": "for the phone"})
        await watcher.send_json({"type": "tool_event", "event": "call"})
        await watcher.send_json({"type": "error", "origin": "web",
                                 "error": "browser turn failed"})
        await watcher.send_json({"type": "error",
                                 "origin": "telegram:111",
                                 "error": "phone turn failed"})

    asyncio.run(run())
    assert sent == [("111", "for the phone"),
                    ("111", "MyClaw hit an error: phone turn failed")]


def test_submit_carries_origin_into_the_result(tmp_path):
    async def run():
        hub = make_hub(tmp_path)
        runtime = hub.runtime("agent:main:main")
        turn = hub.submit(runtime, "hi", origin="discord:5")
        return await asyncio.wait_for(turn.future, 10)

    result = asyncio.run(run())
    assert result["origin"] == "discord:5"


# --------------------------------------------- Discord at the boundary


class FakeChannel:
    def __init__(self, cid):
        self.id = cid
        self.sent = []

    async def send(self, content, embed=None):
        self.sent.append((content, embed))

    async def typing(self):
        self.typed = getattr(self, "typed", 0) + 1


def test_discord_dm_and_server_channel(tmp_path):
    async def run():
        hub = make_hub(tmp_path, discord=ChannelConfig(owners=[OWNER]))
        adapter = DiscordAdapter(hub, "fake-token", lambda line: None)
        dm, room = FakeChannel(555), FakeChannel(777)
        author = SimpleNamespace(bot=False, id=OWNER)
        for channel, guild in ((dm, None), (room, SimpleNamespace())):
            await adapter.on_message(SimpleNamespace(
                author=author, channel=channel, guild=guild,
                content="hello", attachments=[],
            ))
        bot = SimpleNamespace(bot=True, id=1)
        await adapter.on_message(SimpleNamespace(
            author=bot, channel=dm, guild=None, content="loop",
            attachments=[],
        ))
        assert await wait_for(lambda: dm.sent and room.sent)
        return hub, dm, room

    hub, dm, room = asyncio.run(run())
    assert set(hub.runtimes) == {
        "agent:main:main", "agent:main:discord:777:dm:111"
    }
    content, embed = dm.sent[0]
    assert content == "pong"
    assert "15 tokens" in embed.footer.text
    assert len(dm.sent) == 1


# ------------------------------------------------------------ media


def test_provider_inlines_media_for_the_newest_user_message(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "sign.jpg").write_bytes(b"\xff\xd8jpeg")
    messages = [
        {"role": "user", "content": "look [image: media/sign.jpg]"},
        {"role": "assistant", "content": "a trail sign"},
        {"role": "user", "content": "again [image: media/sign.jpg]"},
    ]
    contents = GeminiProvider(keys=["k"])._to_contents(messages)
    assert len(contents[0]["parts"]) == 1
    assert contents[2]["parts"][1]["inlineData"]["mimeType"] == (
        "image/jpeg"
    )
    escape = [{"role": "user", "content": "[image: media/../x.jpg]"}]
    assert len(GeminiProvider(keys=["k"])._to_contents(escape)[0][
        "parts"]) == 1


def test_voice_is_transcribed_and_photo_becomes_a_marker(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    import myclaw.channels.base as base

    def fake_transcribe(rel, model):
        assert (tmp_path / rel).read_bytes() == b"OggS-fake-audio"
        return "remember 4271", Usage(prompt=1, output=1, total=2), 0.1

    monkeypatch.setattr(base, "transcribe", fake_transcribe)
    fake = FakeTelegram()

    async def run():
        hub = make_hub(tmp_path, telegram=ChannelConfig(owners=[OWNER]))
        adapter = TelegramAdapter(hub, TOKEN, lambda line: None,
                                  api=fake.url)
        voice = {"update_id": 1, "message": {
            "message_id": 1, "from": {"id": OWNER},
            "chat": {"id": OWNER, "type": "private"},
            "voice": {"file_id": "v1", "mime_type": "audio/ogg"}}}
        photo = {"update_id": 2, "message": {
            "message_id": 2, "from": {"id": OWNER},
            "chat": {"id": OWNER, "type": "private"},
            "caption": "how far?",
            "photo": [{"file_id": "large", "width": 1280},
                      {"file_id": "small", "width": 90}]}}
        assert adapter.normalize(photo).media[0].ref == "large"
        texts = []
        for item in (voice, photo):
            texts.append(await adapter.prepare(adapter.normalize(item)))
        await adapter.client.aclose()
        return texts

    try:
        voice_text, photo_text = asyncio.run(run())
    finally:
        fake.close()
    assert voice_text == "[voice note transcript] remember 4271"
    assert photo_text.startswith("how far?\n[image: media/")
    assert photo_text.endswith(".jpg]")


# -------------------------------------------------------------- MCP


LEGACY_SERVER = r'''
import json, sys
ready = False
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    method = msg["method"]
    if method == "initialize":
        ready = True
        result = {"protocolVersion": msg["params"]["protocolVersion"],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "legacy", "version": "1"}}
    elif not ready:
        out = {"jsonrpc": "2.0", "id": msg["id"],
               "error": {"code": -32601, "message": "Method not found"}}
        sys.stdout.write(json.dumps(out) + "\n"); sys.stdout.flush()
        continue
    elif method == "tools/list":
        schema = {"$schema": "http://json-schema.org/draft-07/schema#",
                  "type": "object",
                  "properties": {"text": {"type": "string"}},
                  "required": ["text"]}
        result = {"tools": [{"name": "echo", "description": "Echo.",
                             "inputSchema": schema}]}
    elif method == "tools/call":
        text = msg["params"]["arguments"].get("text", "")
        result = {"content": [{"type": "text", "text": text}],
                  "isError": text == "fail"}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                                 "result": result}) + "\r\n")
    sys.stdout.flush()
'''


def test_mcp_host_modern_legacy_and_dead_server(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    script = tmp_path / "legacy_server.py"
    script.write_text(LEGACY_SERVER, encoding="utf-8")
    logs = []
    events = tmp_path / "events.json"
    servers = {
        "calendar": MCPServerConfig(
            command=sys.executable,
            args=["-m", "myclaw.calendar_server", str(events)],
            tier="record",
        ),
        "legacy": MCPServerConfig(command=sys.executable,
                                  args=[str(script)]),
    }

    async def run():
        host = MCPHost(servers, logs.append)
        await host.start()
        registry = ToolRegistry()
        tiers = host.register(registry, asyncio.get_running_loop())

        def calls():
            return [
                registry.execute(ToolCall("calendar__add_event", {
                    "title": "Dentist", "date": "2026-11-03",
                    "time": "10:00", "minutes": 30})),
                registry.execute(ToolCall("calendar__list_events", {
                    "start": "2026-11-01", "end": "2026-11-30"})),
                registry.execute(ToolCall("legacy__echo",
                                          {"text": "hi"})),
                registry.execute(ToolCall("legacy__echo",
                                          {"text": "fail"})),
            ]

        results = await asyncio.to_thread(calls)
        legacy = host.servers["legacy"]
        legacy.proc.kill()
        await wait_for(lambda: not legacy.alive)
        dead = await asyncio.to_thread(
            registry.execute, ToolCall("legacy__echo", {"text": "x"})
        )
        await host.stop()
        return registry, tiers, results, dead, host

    registry, tiers, results, dead, host = asyncio.run(run())
    assert host.servers["calendar"].modern
    assert not host.servers["legacy"].modern
    assert tiers == {"calendar__list_events": "record",
                     "calendar__add_event": "record"}
    assert "$schema" not in registry._tools["legacy__echo"].parameters
    assert results[0] == {"result": "Added Dentist on 2026-11-03 at 10:00."}
    assert results[1] == {"result": "2026-11-03 10:00 Dentist (30 min)"}
    assert results[2] == {"result": "hi"}
    assert results[3] == {"error": "fail"}
    assert "not running" in dead["error"]
    assert any("legacy" in line and "initialized at 2025-11-25" in line
               for line in logs)


def test_mcp_server_loop_answers_protocol_errors():
    info = {"name": "t", "version": "1"}
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {}}

    def ask(method, params):
        return respond({"jsonrpc": "2.0", "id": 1, "method": method,
                        "params": params}, info, [], {})

    assert ask("tools/list", {})["error"]["code"] == -32602
    old = {**meta, "io.modelcontextprotocol/protocolVersion": "2025-06-18"}
    assert ask("tools/list", {"_meta": old})["error"]["code"] == -32022
    assert ask("initialize", {"protocolVersion": "2025-11-25"})[
        "error"]["data"]["supported"] == ["2026-07-28"]
    assert ask("nope", {"_meta": meta})["error"]["code"] == -32601
    found = ask("server/discover", {"_meta": meta})["result"]
    assert found["supportedVersions"] == ["2026-07-28"]
    assert found["resultType"] == "complete"


FAKE_SERVER = r'''
import json, os, sys
NAMES = ["GEMINI_API_KEY", "TELEGRAM_BOT_TOKEN", "DISCORD_BOT_TOKEN",
         "CALENDAR_FILE"]
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    method = msg["method"]
    if method == "server/discover":
        result = {"supportedVersions": ["2026-07-28"]}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": n,
                             "inputSchema": {"type": "object"}}
                            for n in ("big", "ask", "env")]}
    elif msg["params"]["name"] == "big":
        sys.stdout.write("this line is not JSON\n42\nnull\n[]\n")
        result = {"content": [{"type": "text", "text": "x" * 100000}]}
    elif msg["params"]["name"] == "ask":
        result = {"resultType": "input_required", "inputRequests": {}}
    else:
        seen = " ".join(n for n in NAMES if n in os.environ)
        result = {"content": [{"type": "text", "text": seen}]}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                                 "result": result}) + "\n")
    sys.stdout.flush()
'''


def test_mcp_host_survives_big_and_junk_lines_and_hides_keys(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "fake-discord-token")
    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    servers = {"fake": MCPServerConfig(
        command=sys.executable, args=[str(script)],
        env={"CALENDAR_FILE": "events.json"},
    )}

    async def run():
        host = MCPHost(servers, lambda line: None)
        await host.start()
        registry = ToolRegistry()
        host.register(registry, asyncio.get_running_loop())

        def calls():
            return [registry.execute(ToolCall(f"fake__{name}", {}))
                    for name in ("big", "ask", "env")]

        results = await asyncio.to_thread(calls)
        alive = host.servers["fake"].alive
        await host.stop()
        return results, alive

    (big, ask, env), alive = asyncio.run(run())
    assert big == {"result": "x" * 100000}
    assert "unsupported resultType 'input_required'" in ask["error"]
    assert env == {"result": "CALENDAR_FILE"}
    assert alive


def test_mcp_server_reads_utf8_and_answers_bad_lines(tmp_path):
    events = tmp_path / "events.json"
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {}}
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"_meta": meta, "name": "add_event", "arguments": {
                "title": "Café Ágora", "date": "2026-11-03",
                "time": "10:00"}}}
    lines = "not json\n" + json.dumps(call, ensure_ascii=False) + "\n"
    done = subprocess.run(
        [sys.executable, "-m", "myclaw.calendar_server", str(events)],
        input=lines.encode("utf-8"), capture_output=True, cwd=ROOT,
        timeout=60,
    )
    replies = [json.loads(line)
               for line in done.stdout.decode("utf-8").splitlines()]
    assert replies[0]["error"]["code"] == -32700
    assert replies[1]["result"]["isError"] is False
    saved = json.loads(events.read_text(encoding="utf-8"))
    assert saved[0]["title"] == "Café Ágora"


def test_telegram_failing_at_startup_does_not_stop_the_gateway(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)

    async def refuse(self, method, **params):
        raise TelegramError(f"{method}: 502 Bad Gateway")

    monkeypatch.setattr(TelegramAdapter, "call", refuse)
    logs = []

    async def run():
        hub = make_hub(tmp_path, telegram=ChannelConfig(owners=[OWNER]))
        started = await start_channels(hub, logs.append)
        await wait_for(lambda: len(logs) > 1)
        for adapter in started:
            await adapter.stop()
        return [adapter.name for adapter in started]

    assert asyncio.run(run()) == ["telegram"]
    assert logs[:2] == ["telegram: started",
                        "telegram: deleteWebhook: 502 Bad Gateway"]

    async def explode(self):
        raise RuntimeError("no event loop for this adapter")

    monkeypatch.setattr(TelegramAdapter, "start", explode)
    logs.clear()

    async def run_again():
        hub = make_hub(tmp_path, telegram=ChannelConfig(owners=[OWNER]))
        return await start_channels(hub, logs.append)

    assert asyncio.run(run_again()) == []
    assert logs == [
        "telegram: not started: no event loop for this adapter"]


def test_error_frames_carry_the_turn_origin(tmp_path):
    class Broken(StubProvider):
        def generate(self, messages, tools=None, system=None):
            raise RuntimeError("model unavailable")

    frames = []

    class Recorder:
        async def send_json(self, frame):
            frames.append(frame)

    async def run():
        hub = make_hub(tmp_path)
        hub.provider_factory = lambda model: Broken()
        runtime = hub.runtime("agent:main:main")
        runtime.watchers.add(Recorder())
        turn = hub.submit(runtime, "hi", origin="telegram:1")
        try:
            await asyncio.wait_for(turn.future, 10)
        except RuntimeError:
            pass
        await wait_for(lambda: any(f.get("type") == "error"
                                   for f in frames))

    asyncio.run(run())
    errors = [f for f in frames if f.get("type") == "error"]
    assert errors and errors[0]["origin"] == "telegram:1"


def test_mcp_serve_tells_a_steer_from_a_silent_turn(monkeypatch, tmp_path):
    from myclaw import mcp_serve

    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"token": "t"}), encoding="utf-8")
    client = mcp_serve.GatewayClient(config_path)
    answers = iter([{"steered": True}, {"text": None}, {"text": "hi"}])

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return next(answers)

    monkeypatch.setattr(mcp_serve.httpx, "post",
                        lambda *args, **kwargs: Reply())
    said = [client.message_send({"text": "x"}) for _ in range(3)]
    assert said == ["(steered into the running turn)",
                    "(no reply: the agent stayed silent)", "hi"]


STUBBORN_SERVER = r'''
import json, os, sys, time
with open(sys.argv[1], "w") as out:
    out.write(str(os.getpid()))
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    if msg["method"] == "server/discover":
        result = {"supportedVersions": ["2026-07-28"]}
    else:
        result = {"tools": []}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                                 "result": result}) + "\n")
    sys.stdout.flush()
time.sleep(60)
'''


def test_mcp_stop_kills_a_server_behind_a_launcher(tmp_path, monkeypatch):
    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    script = tmp_path / "stubborn.py"
    script.write_text(STUBBORN_SERVER, encoding="utf-8")
    if sys.platform == "win32":
        launcher = tmp_path / "stubborn.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        launcher = tmp_path / "stubborn.sh"
        launcher.write_text(
            f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n')
        launcher.chmod(0o755)
    pid_file = tmp_path / "server.pid"
    servers = {"stubborn": MCPServerConfig(
        command=str(launcher), args=[str(pid_file)])}

    async def run():
        host = MCPHost(servers, lambda line: None)
        await host.start()
        began = time.time()
        await host.stop()
        return time.time() - began, host.servers["stubborn"]

    seconds, server = asyncio.run(run())
    assert seconds < 9
    assert server.proc.returncode is not None
    assert not process_exists(int(pid_file.read_text()))


def process_exists(pid):
    """True while the process runs. A killed process stays in the
    process table as a zombie until its new parent reaps it, and
    os.kill(pid, 0) succeeds on a zombie, so a zombie counts as gone."""
    if sys.platform == "win32":
        found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                               capture_output=True, text=True).stdout
        return str(pid) in found
    if Path("/proc").is_dir():
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return False
        return stat.rsplit(")", 1)[1].split()[0] != "Z"
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                           capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


SLOW_MODERN_SERVER = r'''
import json, sys, time
time.sleep(1.5)
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    if msg["method"] == "initialize":
        out = {"jsonrpc": "2.0", "id": msg["id"], "error": {
            "code": -32022, "message": "initialize is not accepted"}}
    else:
        result = ({"supportedVersions": ["2026-07-28"]}
                  if msg["method"] == "server/discover" else {"tools": []})
        out = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()
'''


def test_slow_modern_server_is_asked_again_after_initialize_is_refused(
    tmp_path, monkeypatch
):
    from myclaw import mcp

    monkeypatch.setenv("MYCLAW_HOME", str(tmp_path))
    monkeypatch.setattr(mcp.MCPServer, "probe_timeout", 0.5)
    script = tmp_path / "slow.py"
    script.write_text(SLOW_MODERN_SERVER, encoding="utf-8")
    servers = {"slow": MCPServerConfig(command=sys.executable,
                                       args=[str(script)])}
    logs = []

    async def run():
        host = MCPHost(servers, logs.append)
        await host.start()
        modern = host.servers["slow"].modern
        await host.stop()
        return modern

    assert asyncio.run(run())
    assert any("modern after a slow start" in line for line in logs)


def test_discord_stop_does_not_wait_for_a_reconnect(tmp_path):
    logs = []

    class Client:
        async def close(self):
            pass

    async def run():
        hub = make_hub(tmp_path, discord=ChannelConfig(owners=[OWNER]))
        adapter = DiscordAdapter(hub, "fake-token", logs.append)
        adapter.client = Client()
        adapter.task = asyncio.create_task(asyncio.sleep(3600))
        began = time.time()
        await adapter.stop()
        return time.time() - began

    assert asyncio.run(run()) < 1
    assert logs == ["discord: stopped"]


def test_token_is_redacted_from_download_errors_and_every_log(tmp_path):
    fake = FakeTelegram()
    fake.download_status = 404
    logs = []

    async def run():
        hub = make_hub(tmp_path, telegram=ChannelConfig(owners=[OWNER]))
        adapter = TelegramAdapter(hub, TOKEN, logs.append, api=fake.url)
        try:
            await adapter.fetch_media(Media("voice", "audio/ogg", "f1"))
        except TelegramError as exc:
            logs.append(str(exc))
        adapter.log(f"telegram: anything with {TOKEN} in it")
        await adapter.client.aclose()

    try:
        asyncio.run(run())
    finally:
        fake.close()
    assert len(logs) == 2
    assert all(TOKEN not in line for line in logs)
    assert all("<TOKEN>" in line for line in logs)

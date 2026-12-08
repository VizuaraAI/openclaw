"""Smoke tests for chapter 3: sessions, compaction, workspace,
and the memory store. Everything here runs offline: embeddings are
faked, the summarizer is a stub provider."""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from myclaw import config  # noqa: E402
from myclaw.agent import AgentLoop  # noqa: E402
from myclaw.memory import (  # noqa: E402
    MAX_FILE_CHARS,
    MemoryStore,
    Workspace,
)
from myclaw.providers import (  # noqa: E402
    LLMProvider,
    LLMResponse,
    ToolCall,
    Usage,
)
from myclaw.sessions import (  # noqa: E402
    Session,
    SessionStore,
    TokenMeter,
    compact,
    flush_memory,
    from_jsonable,
    session_key,
    split_point,
    to_jsonable,
)
from myclaw.tools import default_registry  # noqa: E402


class StubProvider(LLMProvider):
    """Returns a fixed reply; used as the fake summarizer."""

    def __init__(self, text="stub summary"):
        self.text = text
        self.requests = []

    def generate(self, messages, tools=None, system=None):
        self.requests.append(messages)
        return LLMResponse(
            text=self.text,
            tool_calls=[],
            message={"role": "assistant", "content": self.text},
            usage=Usage(prompt=100, output=20, total=120),
            finish_reason="STOP",
            latency_s=0.0,
            model="stub",
        )


def fake_embed(text: str) -> list[float]:
    """Deterministic unit vector from character trigram counts."""
    vec = [0.0] * config.EMBED_DIM
    lower = text.lower()
    for i in range(len(lower) - 2):
        vec[hash(lower[i : i + 3]) % config.EMBED_DIM] += 1.0
    norm = sum(v * v for v in vec) ** 0.5 or 1.0
    return [v / norm for v in vec]


def test_session_roundtrip(tmp_path):
    store = SessionStore(tmp_path)
    session = Session(store, "s-test")
    session.append({"role": "user", "content": "hello"})
    call = ToolCall(name="read_file", args={"path": "x"}, id="c1")
    session.append(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [call],
            "raw": {"role": "model", "parts": []},
            "raw_format": "gemini",
        }
    )
    session.append(
        {
            "role": "tool",
            "name": "read_file",
            "call_id": "c1",
            "content": {"content": "data"},
        }
    )
    reloaded = Session(store, "s-test")
    assert len(reloaded.messages) == 3
    restored = reloaded.messages[1]["tool_calls"][0]
    assert isinstance(restored, ToolCall)
    assert restored.name == "read_file"
    assert reloaded.messages[1]["raw_format"] == "gemini"


def test_torn_final_line_is_skipped(tmp_path):
    store = SessionStore(tmp_path)
    session = Session(store, "s-torn")
    session.append({"role": "user", "content": "kept"})
    with open(store.path("s-torn"), "a", encoding="utf-8") as f:
        f.write('{"type": "message", "id": "evt-99", "mess')
    reloaded = Session(store, "s-torn")
    assert len(reloaded.messages) == 1
    assert reloaded.messages[0]["content"] == "kept"


def test_session_key_shapes():
    assert session_key() == "agent:main:main"
    assert (
        session_key(peer="42", scope="per-peer")
        == "agent:main:dm:42"
    )
    assert (
        session_key("telegram", "42", "per-channel-peer")
        == "agent:main:telegram:dm:42"
    )


def test_resolve_and_reset(tmp_path):
    store = SessionStore(tmp_path)
    first = store.resolve("agent:main:main")
    assert store.resolve("agent:main:main") == first
    second = store.reset("agent:main:main")
    assert second != first
    assert store.resolve("agent:main:main") == second


def test_split_point_keeps_tool_pairs():
    messages = [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "q2"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [ToolCall("exec", {})],
        },
        {"role": "tool", "name": "exec", "content": {}},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "q3"},
        {"role": "assistant", "content": "a3"},
    ]
    cut = split_point(messages)
    assert messages[cut]["role"] == "user"
    assert cut == 6


def test_token_meter():
    meter = TokenMeter()
    meter.observe_message({"role": "user", "content": "x" * 400})
    assert meter.estimate() > 100
    meter.observe_usage(500)
    assert meter.estimate() == 500
    meter.observe_message({"role": "user", "content": "y" * 40})
    assert 500 < meter.estimate() < 530


def test_compaction_and_replay(tmp_path):
    store = SessionStore(tmp_path)
    session = Session(store, "s-compact", context_window=1000)
    for i in range(4):
        session.append({"role": "user", "content": f"q{i}"})
        session.append({"role": "assistant", "content": f"a{i}"})
    stub = StubProvider("the owner asked four questions")
    stats = compact(session, stub)
    assert stats["dropped_messages"] == 4
    assert session.messages[0]["content"].startswith(
        "[Context summary"
    )
    assert len(session.messages) == 5
    reloaded = Session(store, "s-compact")
    assert [m["content"] for m in reloaded.messages] == [
        m["content"] for m in session.messages
    ]


def test_agent_budget_rail(tmp_path):
    class LoopingProvider(LLMProvider):
        def generate(self, messages, tools=None, system=None):
            call = ToolCall("read_file", {"path": "x"}, id="c")
            return LLMResponse(
                text="",
                tool_calls=[call],
                message={
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [call],
                },
                usage=Usage(prompt=900, output=100, total=1000),
                finish_reason="STOP",
                latency_s=0.0,
                model="stub",
            )

    agent = AgentLoop(
        provider=LoopingProvider(),
        registry=default_registry(),
        max_turn_tokens=1500,
    )
    stats = agent.run("go")
    assert stats.model_calls == 2
    assert "[token budget]" in agent.last_reply


def test_workspace_prompt_order(tmp_path):
    ws = Workspace(tmp_path)
    (tmp_path / "AGENTS.md").write_text("agents", encoding="utf-8")
    (tmp_path / "SOUL.md").write_text("soul", encoding="utf-8")
    (tmp_path / "USER.md").write_text("user", encoding="utf-8")
    (tmp_path / "MEMORY.md").write_text("memory", encoding="utf-8")
    day = time.strftime("%Y-%m-%d")
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / f"{day}.md").write_text(
        "today", encoding="utf-8"
    )
    prompt = ws.system_prompt("base")
    order = [
        prompt.index("base"),
        prompt.index("## AGENTS.md"),
        prompt.index("## SOUL.md"),
        prompt.index("## USER.md"),
        prompt.index("## MEMORY.md"),
        prompt.index(f"## memory/{day}.md"),
    ]
    assert order == sorted(order)


def test_memory_store_hybrid(tmp_path):
    store = MemoryStore(tmp_path / "m.sqlite", embed_fn=fake_embed)
    a = store.save("the home server is called walnut")
    b = store.save("the owner prefers short replies")
    hits = store.vector_search("walnut server", k=2)
    assert hits[0]["id"] == a
    kw = store.keyword_search("walnut", k=2)
    assert kw[0]["id"] == a
    merged = store.search("walnut server", k=2)
    assert merged[0]["id"] == a
    assert "score" in merged[0]
    old = store.save("the owner prefers short replies indeed")
    store.db.execute(
        "UPDATE memories SET created_at = ? WHERE id = ?",
        (time.time() - 90 * 86400, old),
    )
    store.db.commit()
    fresh_first = store.search("short replies", k=3)
    ids = [r["id"] for r in fresh_first]
    assert ids.index(b) < ids.index(old)
    store.close()


def test_registry_subset():
    registry = default_registry()
    small = registry.subset({"read_file", "write_file"})
    assert sorted(small.names()) == ["read_file", "write_file"]


if __name__ == "__main__":
    import inspect
    import tempfile

    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_"):
            continue
        params = inspect.signature(fn).parameters
        try:
            if "tmp_path" in params:
                with tempfile.TemporaryDirectory() as tmp:
                    fn(Path(tmp))
            else:
                fn()
            print(f"ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    sys.exit(1 if failures else 0)


def test_keymap_write_leaves_one_valid_file(tmp_path):
    store = SessionStore(tmp_path)
    first = store.resolve("agent:main:main")
    second = store.reset("agent:main:main")
    assert first != second
    saved = json.loads(
        (tmp_path / "current.json").read_text(encoding="utf-8")
    )
    assert saved == {"agent:main:main": second}
    assert not (tmp_path / "current.tmp").exists()


def test_damaged_keymap_names_the_file(tmp_path):
    store = SessionStore(tmp_path)
    (tmp_path / "current.json").write_text(
        '{"agent:main:main": "s-', encoding="utf-8"
    )
    try:
        store.resolve("agent:main:main")
    except RuntimeError as exc:
        assert "current.json" in str(exc)
    else:
        raise AssertionError("a damaged key map must not load")


def test_workspace_marks_a_truncated_file(tmp_path):
    workspace = Workspace(tmp_path)
    (tmp_path / "USER.md").write_text("short", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text(
        "x" * (MAX_FILE_CHARS + 50), encoding="utf-8"
    )
    assert workspace.read("USER.md") == "short"
    text = workspace.read("AGENTS.md")
    assert text.startswith("x" * MAX_FILE_CHARS)
    assert text.endswith(
        f"[AGENTS.md truncated at {MAX_FILE_CHARS} characters]"
    )


def test_limit_writes_allows_one_path(tmp_path):
    registry = default_registry().subset({"read_file", "write_file"})
    daily = tmp_path / "memory" / "2026-08-19.md"
    registry.limit_writes(daily)
    refused = registry.execute(
        ToolCall(
            name="write_file",
            args={
                "path": str(tmp_path / "SOUL.md"),
                "content": "new soul",
            },
        )
    )
    assert "may write only" in refused["error"]
    assert not (tmp_path / "SOUL.md").exists()
    written = registry.execute(
        ToolCall(
            name="write_file",
            args={"path": daily.as_posix(), "content": "a fact"},
        )
    )
    assert written == {"written_bytes": 6}
    assert daily.read_text(encoding="utf-8") == "a fact"
    full = default_registry()
    full.subset({"write_file"}).limit_writes(daily)
    assert "error" not in full.execute(
        ToolCall(
            name="write_file",
            args={"path": str(tmp_path / "other.md"), "content": "x"},
        )
    )


class ScriptedProvider(LLMProvider):
    """Plays back a list of tool calls and text replies in order."""

    def __init__(self, script):
        self.script = list(script)
        self.model = "stub"

    def generate(self, messages, tools=None, system=None):
        item = self.script.pop(0)
        calls = [item] if isinstance(item, ToolCall) else []
        text = "" if calls else item
        message = {"role": "assistant", "content": text or None}
        if calls:
            message["tool_calls"] = calls
        return LLMResponse(
            text=text,
            tool_calls=calls,
            message=message,
            usage=Usage(prompt=10, output=5, total=15),
            finish_reason="STOP",
            latency_s=0.0,
            model="stub",
        )


def test_flush_writes_only_the_daily_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "SOUL.md").write_text("original", encoding="utf-8")
    day = time.strftime("%Y-%m-%d", time.localtime())
    daily = workspace / "memory" / f"{day}.md"
    provider = ScriptedProvider(
        [
            ToolCall(
                name="write_file",
                args={
                    "path": (workspace / "SOUL.md").as_posix(),
                    "content": "overwritten",
                },
                id="c1",
            ),
            ToolCall(
                name="write_file",
                args={"path": daily.as_posix(), "content": "a fact"},
                id="c2",
            ),
            "NO_REPLY",
        ]
    )
    registry = default_registry()
    agent = AgentLoop(provider=provider, registry=registry)
    flush_memory(agent, workspace)
    assert (workspace / "SOUL.md").read_text(
        encoding="utf-8"
    ) == "original"
    assert daily.read_text(encoding="utf-8") == "a fact"
    assert agent.registry is registry
    assert "exec" in agent.registry.names()

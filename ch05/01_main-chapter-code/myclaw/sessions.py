import json
import time
import uuid
from pathlib import Path
from typing import Any

from myclaw import config
from myclaw.agent import PermissionGate
from myclaw.providers import LLMProvider, ToolCall, Usage

SILENT_REPLY = "NO_REPLY"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_session_id() -> str:
    """A sortable, unique session id."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    return f"s-{stamp}-{uuid.uuid4().hex[:6]}"


def session_key(
    channel: str = "terminal",
    peer: str = "owner",
    scope: str = "main",
) -> str:
    """Map a message's origin to the session it belongs to."""
    if scope == "main":
        return "agent:main:main"
    if scope == "per-peer":
        return f"agent:main:dm:{peer}"
    if scope == "per-channel-peer":
        return f"agent:main:{channel}:dm:{peer}"
    raise ValueError(f"unknown scope: {scope}")


def to_jsonable(message: dict[str, Any]) -> dict[str, Any]:
    """Make a history message JSON-safe (ToolCall objects to dicts)."""
    if not message.get("tool_calls"):
        return message
    out = dict(message)
    out["tool_calls"] = [
        {"name": c.name, "args": c.args, "id": c.id}
        for c in message["tool_calls"]
    ]
    return out


def from_jsonable(message: dict[str, Any]) -> dict[str, Any]:
    """Rebuild ToolCall objects when loading a session from disk."""
    if not message.get("tool_calls"):
        return message
    out = dict(message)
    out["tool_calls"] = [
        ToolCall(**c) for c in message["tool_calls"]
    ]
    return out


class SessionStore:
    """Owns the sessions directory: one JSONL file per session id,
    plus the mapping from session keys to current session ids."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or config.home() / "sessions")
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, session_id: str) -> Path:
        return self.root / f"{session_id}.jsonl"

    def append(
        self, session_id: str, event: dict[str, Any]
    ) -> None:
        """Write one event as one line; nothing is ever rewritten."""
        line = json.dumps(event, ensure_ascii=False)
        with open(
            self.path(session_id), "a", encoding="utf-8"
        ) as f:
            f.write(line + "\n")

    def read(self, session_id: str) -> list[dict[str, Any]]:
        """All events, up to a torn final line if there is one."""
        path = self.path(session_id)
        if not path.exists():
            return []
        events = []
        for line in path.read_text(
            encoding="utf-8"
        ).splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                break
        return events

    def _keymap(self) -> dict[str, str]:
        path = self.root / "current.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"{path} is not valid JSON; repair or delete it"
            ) from exc

    def _save_keymap(self, mapping: dict[str, str]) -> None:
        path = self.root / "current.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(mapping, indent=2), encoding="utf-8"
        )
        tmp.replace(path)

    def mapping(self) -> dict[str, str]:
        """A copy of the key -> current-session-id map."""
        return dict(self._keymap())

    def resolve(self, key: str) -> str:
        """The current session id for a key, created if missing."""
        mapping = self._keymap()
        if key not in mapping:
            mapping[key] = new_session_id()
            self._save_keymap(mapping)
        return mapping[key]

    def reset(self, key: str) -> str:
        """Point the key at a fresh id; the old file stays on disk
        as an archive, exactly as it was."""
        mapping = self._keymap()
        mapping[key] = new_session_id()
        self._save_keymap(mapping)
        return mapping[key]


class TokenMeter:
    """Track context size: the API's own count for everything it has
    seen, plus a chars/4 estimate for content added since."""

    def __init__(self) -> None:
        self.known = 0
        self.pending_chars = 0

    def observe_usage(self, prompt_tokens: int) -> None:
        """A model call just reported the real prompt size."""
        self.known = prompt_tokens
        self.pending_chars = 0

    def observe_message(self, message: dict[str, Any]) -> None:
        """New content the API has not measured yet."""
        self.pending_chars += len(
            json.dumps(message, default=str)
        )

    def estimate(self) -> int:
        return self.known + self.pending_chars // 4


class Session:
    """One conversation: its message list, its file, its size."""

    def __init__(
        self,
        store: SessionStore,
        session_id: str,
        context_window: int = config.CONTEXT_WINDOW,
    ) -> None:
        self.store = store
        self.id = session_id
        self.context_window = context_window
        self.meter = TokenMeter()
        self.flushed_this_cycle = False
        self.messages: list[dict[str, Any]] = []
        self.event_ids: list[str] = []
        self._seq = 0
        self._load()

    def _load(self) -> None:
        """Replay the event file to rebuild the message list."""
        events = self.store.read(self.id)
        if not events:
            self.store.append(
                self.id,
                {
                    "type": "session",
                    "version": 1,
                    "id": self.id,
                    "timestamp": _now(),
                    "cwd": str(Path.cwd()),
                },
            )
            return
        for event in events:
            if event["type"] == "message":
                self.messages.append(
                    from_jsonable(event["message"])
                )
                self.event_ids.append(event["id"])
            elif event["type"] == "compaction":
                self._apply_compaction(event)
        self._seq = sum(
            1 for e in events if e["type"] != "session"
        )
        for message in self.messages:
            self.meter.observe_message(to_jsonable(message))

    def _apply_compaction(self, event: dict[str, Any]) -> None:
        """Replaying a compaction event drops what it dropped."""
        keep = event["first_kept_id"]
        cut = (
            self.event_ids.index(keep)
            if keep in self.event_ids
            else len(self.messages)
        )
        summary = {"role": "user", "content": event["summary"]}
        self.messages[:cut] = [summary]
        self.event_ids[:cut] = [event["id"]]

    def log_event(self, event: dict[str, Any]) -> str:
        """Stamp an id and timestamp on an event and write it."""
        self._seq += 1
        event_id = f"evt-{self._seq}"
        event = {
            "type": event.pop("type"),
            "id": event_id,
            "timestamp": _now(),
            **event,
        }
        self.store.append(self.id, event)
        return event_id

    def append(self, message: dict[str, Any]) -> None:
        """Add one message to the list and one line to the file."""
        jsonable = to_jsonable(message)
        event_id = self.log_event(
            {"type": "message", "message": jsonable}
        )
        self.messages.append(message)
        self.event_ids.append(event_id)
        self.meter.observe_message(jsonable)


def split_point(messages: list[dict[str, Any]]) -> int:
    """Where 'recent' begins: the first user message at or past the
    midpoint. Cutting only at a user message keeps every tool call
    next to the result the model needs to make sense of it."""
    cut = len(messages) // 2
    while cut < len(messages) and (
        messages[cut]["role"] != "user"
    ):
        cut += 1
    return cut


def render_transcript(messages: list[dict[str, Any]]) -> str:
    """Flatten history to plain text for the summarizer. Raw
    provider blobs (thought signatures) do not transfer between
    models, so the summarizer gets text, not turns."""
    lines = []
    for m in messages:
        if m["role"] == "tool":
            body = json.dumps(m["content"])[:400]
            lines.append(f"[tool {m['name']}] {body}")
        elif m.get("tool_calls"):
            calls = ", ".join(
                f"{c.name}({json.dumps(c.args)[:120]})"
                for c in m["tool_calls"]
            )
            lines.append(f"assistant calls: {calls}")
        else:
            lines.append(f"{m['role']}: {m['content']}")
    return "\n".join(lines)


SUMMARY_PROMPT = (
    "Below is the older part of a conversation between an owner "
    "and their agent. Summarize it for the agent's own future "
    "reference. Keep facts about the owner and their machines, "
    "decisions made, open tasks, and tool results that still "
    "matter. Drop greetings and repetition. Write terse notes.\n\n"
)


def summarize(
    provider: LLMProvider, older: list[dict[str, Any]]
) -> tuple[str, Usage]:
    """One cheap-model call that turns old turns into notes."""
    request = [
        {
            "role": "user",
            "content": SUMMARY_PROMPT + render_transcript(older),
        }
    ]
    response = provider.generate(request)
    return response.text, response.usage


def compact(
    session: Session, summarizer: LLMProvider
) -> dict[str, Any]:
    """Replace the older half of the session with a summary. The
    event goes to the file first, so a replay after a crash lands
    in the same state."""
    cut = split_point(session.messages)
    if cut == 0 or cut >= len(session.messages):
        return {"skipped": "nothing old enough to compact"}
    older = session.messages[:cut]
    tokens_before = session.meter.estimate()
    text, usage = summarize(summarizer, older)
    summary = {
        "role": "user",
        "content": (
            "[Context summary of earlier conversation]\n" + text
        ),
    }
    event_id = session.log_event(
        {
            "type": "compaction",
            "summary": summary["content"],
            "first_kept_id": session.event_ids[cut],
            "tokens_before": tokens_before,
        }
    )
    session.messages[:cut] = [summary]
    session.event_ids[:cut] = [event_id]
    session.meter.known = 0
    session.meter.pending_chars = 0
    for message in session.messages:
        session.meter.observe_message(to_jsonable(message))
    session.flushed_this_cycle = False
    return {
        "dropped_messages": cut,
        "tokens_before": tokens_before,
        "tokens_after_est": session.meter.estimate(),
        "summary_call_tokens": usage.total,
    }


FLUSH_PROMPT = (
    "Pre-compaction memory flush. This session is close to being "
    "compacted; details from its older half will be reduced to a "
    "summary. Save any durable notes you will want later by "
    "appending them to {daily} with write_file (read it first if "
    "it exists, and keep its content). Facts about the owner, "
    "decisions, and unfinished tasks belong there. Do not edit "
    "AGENTS.md, SOUL.md, USER.md, or MEMORY.md. If there is "
    "nothing worth saving, reply with exactly NO_REPLY."
)


def flush_memory(agent: Any, workspace_dir: Path) -> Any:
    """Run one silent turn that lets the agent save its notes.
    Only the file tools are reachable while it runs, and the gate
    is swapped for a non-interactive one: a silent turn cannot
    stop to ask the owner a question."""
    day = time.strftime("%Y-%m-%d", time.localtime())
    daily = workspace_dir / "memory" / f"{day}.md"
    allowed = {"read_file", "write_file"}
    full, gate = agent.registry, agent.gate
    agent.registry = full.subset(allowed)
    agent.registry.limit_writes(daily)
    agent.gate = PermissionGate(
        policies={"read_file": "silent", "write_file": "record"}
    )
    try:
        return agent.run(
            FLUSH_PROMPT.format(daily=daily.as_posix())
        )
    finally:
        agent.registry = full
        agent.gate = gate


def maintain(
    agent: Any,
    session: Session,
    summarizer: LLMProvider,
    workspace_dir: Path,
) -> list[str]:
    """After a turn: flush memory near the threshold, compact past
    it. Returns human-readable notes about what ran."""
    notes: list[str] = []
    limit = int(session.context_window * config.COMPACT_AT)
    estimate = session.meter.estimate()
    if estimate < limit - config.FLUSH_MARGIN_TOKENS:
        return notes
    if not session.flushed_this_cycle:
        flush_memory(agent, workspace_dir)
        session.flushed_this_cycle = True
        notes.append(
            f"memory flush ran at ~{estimate} tokens "
            f"(compaction threshold {limit})"
        )
    if session.meter.estimate() >= limit:
        stats = compact(session, summarizer)
        notes.append(f"compacted: {stats}")
    return notes

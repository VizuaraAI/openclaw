import json
from pathlib import Path

from myclaw import config
from myclaw.agent import AgentLoop, PermissionGate
from myclaw.memory import (
    MemoryStore,
    Workspace,
    register_memory_tools,
)
from myclaw.providers import GeminiProvider
from myclaw.sessions import (
    SILENT_REPLY,
    Session,
    SessionStore,
    flush_memory,
    maintain,
    session_key,
)
from myclaw.tools import default_registry

SYSTEM_PROMPT = (
    "You are MyClaw, a personal assistant running on the owner's "
    "machine. You can use the provided tools to act on their behalf. "
    "Prefer checking real data over guessing; keep replies short."
)


def _print_event(kind: str, data: dict) -> None:
    if kind == "call":
        call = data["call"]
        print(f"  [tool] {call.name} {call.args}")
    elif kind == "result":
        result = str(data["result"])
        if len(result) > 200:
            result = result[:200] + "..."
        print(f"  [{data['how']}] -> {result}")
    elif kind == "trip":
        print(f"  [breaker] {data['reason']}")
    elif kind == "steer":
        print(f"  [steer] picked up: {data['text']!r}")


def build_agent(
    session: Session, workspace: Workspace, memory: MemoryStore
) -> AgentLoop:
    """Wire provider, tools, memory, and session into an agent."""
    registry = default_registry()
    register_memory_tools(registry, memory)
    prompt = workspace.system_prompt(SYSTEM_PROMPT)
    return AgentLoop(
        provider=GeminiProvider(),
        registry=registry,
        gate=PermissionGate(ask_fn=input),
        system_prompt=prompt,
        on_event=_print_event,
        session=session,
    )


def export_markdown(session: Session, path: Path) -> int:
    """Write the session as a readable Markdown transcript."""
    lines = [f"# MyClaw session {session.id}", ""]
    for m in session.messages:
        if m["role"] == "tool":
            body = json.dumps(m["content"])[:200]
            lines.append(f"**tool {m['name']}** -> `{body}`")
        elif m.get("tool_calls"):
            calls = ", ".join(c.name for c in m["tool_calls"])
            lines.append(f"**myclaw calls:** {calls}")
        else:
            who = "you" if m["role"] == "user" else "myclaw"
            lines.append(f"**{who}:** {m['content']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return len(session.messages)


def print_status(agent: AgentLoop, session: Session,
                 memory: MemoryStore) -> None:
    estimate = session.meter.estimate()
    limit = int(session.context_window * config.COMPACT_AT)
    print(f"  session   {session.id}")
    print(f"  messages  {len(session.messages)}")
    print(
        f"  context   ~{estimate} tokens of {limit} "
        f"(compaction at {int(config.COMPACT_AT * 100)}% of "
        f"{session.context_window})"
    )
    print(f"  model     {agent.provider.model}")
    print(f"  memories  {memory.count()} saved")


def main() -> None:
    store = SessionStore()
    workspace = Workspace()
    memory = MemoryStore()
    summarizer = GeminiProvider(model=config.CHEAP_MODEL)
    key = session_key()
    session = Session(store, store.resolve(key))
    agent = build_agent(session, workspace, memory)
    print(
        f"MyClaw (model {agent.provider.model}, "
        f"session {session.id}, "
        f"{len(session.messages)} messages restored)"
    )
    print("Commands: /new /model /status /export /quit")
    while True:
        try:
            line = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        if line.startswith("/"):
            parts = line.split(maxsplit=1)
            command, arg = parts[0], (
                parts[1] if len(parts) > 1 else ""
            )
            if command == "/new":
                if session.messages:
                    flush_memory(agent, workspace.root)
                session = Session(store, store.reset(key))
                agent = build_agent(session, workspace, memory)
                print(f"  new session: {session.id}")
            elif command == "/model":
                if arg:
                    agent.provider.model = arg
                print(f"  model: {agent.provider.model}")
            elif command == "/status":
                print_status(agent, session, memory)
            elif command == "/export":
                path = Path(arg or f"{session.id}.md")
                count = export_markdown(session, path)
                print(f"  exported {count} messages to {path}")
            else:
                print(f"  unknown command: {command}")
            continue
        stats = agent.run(line)
        reply = agent.last_reply
        if reply.strip() == SILENT_REPLY:
            print("\nmyclaw> (silent)")
        else:
            print(f"\nmyclaw> {reply}")
        print(
            f"  (model calls: {stats.model_calls}, "
            f"tool runs: {stats.tool_runs}, "
            f"tokens: {stats.usage.total}, "
            f"context: ~{session.meter.estimate()}, "
            f"time: {stats.latency_s:.1f}s)"
        )
        for note in maintain(
            agent, session, summarizer, workspace.root
        ):
            print(f"  [session] {note}")


if __name__ == "__main__":
    main()

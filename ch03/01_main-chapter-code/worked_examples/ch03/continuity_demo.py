"""Capture the same restart with a session attached: the fact
survives because the second process replays the session file.

Run from the repo root:
    python worked_examples/ch03/continuity_demo.py
(spawns itself twice, once per phase)
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).parent
os.environ["MYCLAW_HOME"] = str(HERE / "home")

TELL = "My home server is called walnut and it runs Debian."
ASK = "What is my home server called?"


def build(session):
    from myclaw.agent import AgentLoop, PermissionGate
    from myclaw.providers import GeminiProvider
    from myclaw.repl import SYSTEM_PROMPT
    from myclaw.tools import default_registry

    return AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=lambda prompt: "n"),
        system_prompt=SYSTEM_PROMPT,
        on_event=lambda kind, data: print(f"  [{kind}] {data}")
        if kind in ("call", "trip")
        else None,
        session=session,
    )


def phase(message: str) -> None:
    from myclaw.sessions import Session, SessionStore, session_key

    store = SessionStore()
    session = Session(store, store.resolve(session_key()))
    print(
        f"session {session.id}: "
        f"{len(session.messages)} messages restored"
    )
    agent = build(session)
    stats = agent.run(message)
    print(f"you> {message}")
    print(f"myclaw> {agent.last_reply}")
    print(
        f"  prompt={stats.usage.prompt} total={stats.usage.total} "
        f"context~{session.meter.estimate()}"
    )


def main() -> None:
    lines = [
        "=== ch3 worked example: the restart, with a session ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "--- process 1 ---",
    ]
    for label, message in (("1", TELL), ("2", ASK)):
        result = subprocess.run(
            [sys.executable, __file__, message],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=HERE.parents[1],
            env=os.environ,
        )
        if label == "2":
            lines.append("--- process 2 (fresh process) ---")
        lines.append(result.stdout.rstrip())
        if result.returncode != 0:
            lines.append(f"STDERR: {result.stderr[-800:]}")
        lines.append("")
    sessions_dir = HERE / "home" / "sessions"
    mapping = json.loads(
        (sessions_dir / "current.json").read_text(encoding="utf-8")
    )
    session_id = mapping["agent:main:main"]
    file_lines = (
        (sessions_dir / f"{session_id}.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    lines.append(
        f"--- session file {session_id}.jsonl "
        f"({len(file_lines)} lines) ---"
    )
    lines += file_lines
    text = "\n".join(lines)
    (HERE / "continuity_demo.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        phase(sys.argv[1])
    else:
        main()

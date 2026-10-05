"""Capture the token-budget rail tripping on a real turn: a task
that wants several tool rounds, on a turn budget that does not
cover them.

Run from the repo root:
    python worked_examples/ch03/budget_rail_demo.py
"""

import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).parent
os.environ["MYCLAW_HOME"] = str(HERE / "home")

from myclaw.agent import AgentLoop, PermissionGate  # noqa: E402
from myclaw.providers import GeminiProvider  # noqa: E402
from myclaw.repl import SYSTEM_PROMPT  # noqa: E402
from myclaw.sessions import Session, SessionStore  # noqa: E402
from myclaw.tools import default_registry  # noqa: E402

DOC = (
    "Service notes for {name}.\n"
    + "Line {i}: routine maintenance detail, nothing unusual.\n"
    * 40
)

TASK = (
    "Start with worked_examples/ch03/home/docs/a.txt. Each "
    "file's last line names the next file to read. Follow the "
    "chain to its end, then summarize every file in one line "
    "each."
)


def main() -> None:
    docs = HERE / "home" / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    chain = {"a": "b.txt", "b": "c.txt", "c": "d.txt", "d": None}
    for name, nxt in chain.items():
        body = f"Service notes for {name}.txt\n" + "".join(
            f"line {i}: routine maintenance detail for "
            f"{name}, nothing unusual.\n"
            for i in range(1, 41)
        )
        tail = (
            f"next file: {nxt}\n"
            if nxt
            else "end of chain; no further files.\n"
        )
        (docs / f"{name}.txt").write_text(
            body + tail, encoding="utf-8"
        )

    events = []

    def show(kind, data):
        if kind == "call":
            events.append(
                f"  [tool] {data['call'].name} "
                f"{data['call'].args}"
            )
        elif kind == "trip":
            events.append(f"  [trip] {data['reason']}")

    store = SessionStore()
    session = Session(store, "s-budget-demo")
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=lambda prompt: "y"),
        system_prompt=SYSTEM_PROMPT,
        on_event=show,
        session=session,
        max_turn_tokens=3_000,
    )
    stats = agent.run(TASK)
    lines = [
        "=== ch3 worked example: the token-budget rail ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {agent.provider.model}  "
        "max_turn_tokens: 3000",
        "",
        f"you> {TASK}",
        *events,
        f"myclaw> {agent.last_reply}",
        "",
        f"model calls: {stats.model_calls}  "
        f"tool runs: {stats.tool_runs}  "
        f"turn total tokens: {stats.usage.total} "
        f"(prompt {stats.usage.prompt}, "
        f"thoughts {stats.usage.thoughts}, "
        f"output {stats.usage.output})",
    ]
    text = "\n".join(lines)
    (HERE / "budget_rail_demo.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

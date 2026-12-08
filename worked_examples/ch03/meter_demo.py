"""Capture the token meter against the API's own counts: before
each model call, record the meter's estimate; after it, record the
promptTokenCount the API reports for that same context.

Run from the repo root:
    python worked_examples/ch03/meter_demo.py
"""

import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch03" / "01_main-chapter-code"))

HERE = Path(__file__).parent
os.environ["MYCLAW_HOME"] = str(HERE / "home")

from myclaw.agent import AgentLoop, PermissionGate  # noqa: E402
from myclaw.providers import GeminiProvider  # noqa: E402
from myclaw.repl import SYSTEM_PROMPT  # noqa: E402
from myclaw.sessions import Session, SessionStore  # noqa: E402
from myclaw.tools import ToolRegistry  # noqa: E402

TURNS = [
    "Which Debian release is current, roughly? One sentence.",
    "My server walnut still runs Debian 12. Is an upgrade urgent?",
    "List three things to check before a major version upgrade.",
    "Write a two-line upgrade checklist header for my notes.",
]


def main() -> None:
    store = SessionStore()
    session = Session(store, "s-meter-demo")
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=ToolRegistry(),
        gate=PermissionGate(ask_fn=lambda prompt: "n"),
        system_prompt=SYSTEM_PROMPT,
        session=session,
    )
    lines = [
        "=== ch3 worked example: meter estimate vs API truth ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {agent.provider.model}",
        "",
        "turn | estimate before call | promptTokenCount | error",
    ]
    for i, text in enumerate(TURNS, 1):
        estimate = session.meter.estimate()
        stats = agent.run(text)
        actual = stats.usage.prompt
        est_full = estimate + _user_cost(text)
        error = est_full - actual
        pct = 100.0 * error / actual
        lines.append(
            f"{i:>4} | {est_full:>20} | {actual:>16} | "
            f"{error:+d} ({pct:+.1f}%)"
        )
    lines += [
        "",
        "estimate = meter value just before the call, including",
        "the new user message (chars/4 for unmeasured content;",
        "the system prompt is counted by the API, not the meter,",
        "so the first row shows the meter's blind spot).",
    ]
    text = "\n".join(lines)
    (HERE / "meter_demo.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


def _user_cost(message: str) -> int:
    import json

    payload = {"role": "user", "content": message}
    return len(json.dumps(payload)) // 4


if __name__ == "__main__":
    main()

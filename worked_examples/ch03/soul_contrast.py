"""Capture the same question answered under two different SOUL.md
files. Fresh session for each; no tools, so the difference is the
persona alone.

Run from the repo root:
    python worked_examples/ch03/soul_contrast.py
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
from myclaw.memory import Workspace  # noqa: E402
from myclaw.providers import GeminiProvider  # noqa: E402
from myclaw.repl import SYSTEM_PROMPT  # noqa: E402
from myclaw.sessions import Session, SessionStore  # noqa: E402
from myclaw.tools import ToolRegistry  # noqa: E402
from setup_home import main as setup_home  # noqa: E402

QUESTION = (
    "walnut's data disk hit 85% full last night. What should I do?"
)

SOUL_B = """\
# SOUL.md - Who you are

You are MyClaw, the owner's personal agent.

- Be warm and chatty; a little enthusiasm is welcome.
- Explain your reasoning step by step before giving the answer.
- Offer reassurance when something looks broken.
- Close with an open question inviting the next step.
"""


def ask(label: str, session_id: str) -> list[str]:
    workspace = Workspace()
    store = SessionStore()
    session = Session(store, session_id)
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=ToolRegistry(),
        gate=PermissionGate(ask_fn=lambda prompt: "n"),
        system_prompt=workspace.system_prompt(SYSTEM_PROMPT),
        session=session,
    )
    stats = agent.run(QUESTION)
    return [
        f"--- {label} ---",
        f"you> {QUESTION}",
        f"myclaw> {agent.last_reply}",
        f"  (output tokens: {stats.usage.output}, "
        f"time: {stats.latency_s:.1f}s)",
        "",
    ]


def main() -> None:
    soul_path = HERE / "home" / "workspace" / "SOUL.md"
    if not soul_path.exists():
        setup_home()
    soul_a = soul_path.read_text(encoding="utf-8")
    lines = [
        "=== ch3 worked example: one question, two souls ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    try:
        lines += ask("SOUL A (the default: direct, terse)",
                     "s-soul-a")
        soul_path.write_text(SOUL_B, encoding="utf-8")
        lines += ask("SOUL B (warm, step-by-step)", "s-soul-b")
    finally:
        soul_path.write_text(soul_a, encoding="utf-8")
    text = "\n".join(lines)
    (HERE / "soul_contrast.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

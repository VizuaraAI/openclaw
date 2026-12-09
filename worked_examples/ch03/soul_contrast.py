"""Capture the same question answered under two different SOUL.md
files. Fresh session for each; no tools, so the difference is the
persona alone.

The chapter's experiment ran after the memory flush of section 3.2
had written the owner's facts into the daily log. The setup below
recreates that state: it writes today's daily log into the capture
home with the facts that flush saved, so the workspace chain loads
them into both system prompts.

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
from myclaw.sessions import (  # noqa: E402
    Session,
    SessionStore,
    new_session_id,
)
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

# The daily log the section 3.2 flush wrote, as the chapter's
# compaction capture prints it, with today's date in place of
# 2026-08-19.
DAILY_LOG = """\
# Memory Update - {day}

## Infrastructure & Hardware (Home Server: walnut)
- Backs up nightly at 02:00 to an external USB disk.
- Failing disk identified in bay 3: Seagate ST4000VN006 4TB (serial ZW-4471), 12 reallocated sectors and rising.
- Incoming hardware: Ordered 32 GB of ECC RAM for walnut (142 euros).

## Network Info
- Router admin page: 192.168.1.1
- Guest Wi-Fi name: chestnut-guest

## Tasks & Plans
- Upcoming (Saturday): Move the photo archive to the new 4 TB disk in bay 1.
"""


def write_daily_log() -> Path:
    """Write today's daily log, unless the home already has one."""
    day = time.strftime("%Y-%m-%d", time.localtime())
    path = HERE / "home" / "workspace" / "memory" / f"{day}.md"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DAILY_LOG.format(day=day), encoding="utf-8")
    return path


def ask(label: str) -> list[str]:
    workspace = Workspace()
    store = SessionStore()
    session = Session(store, new_session_id())  # a new file every run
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
    write_daily_log()
    soul_a = soul_path.read_text(encoding="utf-8")
    lines = [
        "=== ch3 worked example: one question, two souls ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    try:
        lines += ask("SOUL A (the default: direct, terse)")
        soul_path.write_text(SOUL_B, encoding="utf-8")
        lines += ask("SOUL B (warm, step-by-step)")
    finally:
        soul_path.write_text(soul_a, encoding="utf-8")
    text = "\n".join(lines)
    (HERE / "soul_contrast.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

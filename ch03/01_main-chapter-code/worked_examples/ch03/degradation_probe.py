"""Probe the compacted session for content the summary did not
keep: the exact wording of earlier model-authored answers.

Run AFTER compaction_run.py, from the repo root:
    python worked_examples/ch03/degradation_probe.py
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

PROBES = [
    "What total wattage did we estimate for walnut when we "
    "sized the UPS?",
    "Repeat the morning disk-swap checklist you wrote for me, "
    "exactly as you gave it.",
    "Which exact smartctl command did you tell me to use for "
    "the failing disk?",
    "Which SMART attribute IDs did you tell me to watch on "
    "that disk?",
]


def main() -> None:
    store = SessionStore()
    session = Session(store, "s-compaction-demo",
                      context_window=8_000)
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=lambda prompt: "n"),
        system_prompt=SYSTEM_PROMPT,
        session=session,
    )
    out = [
        "=== ch3 worked example: what the summary lost ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"session: {session.id} "
        f"({len(session.messages)} messages after compaction)",
        "",
    ]
    for probe in PROBES:
        stats = agent.run(probe)
        out.append(f"you> {probe}")
        out.append(f"myclaw> {agent.last_reply}")
        out.append(f"  (prompt={stats.usage.prompt})")
        out.append("")
    text = "\n".join(out)
    (HERE / "degradation_probe.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

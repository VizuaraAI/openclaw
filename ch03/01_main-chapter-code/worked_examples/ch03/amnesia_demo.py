"""Capture the chapter-2 agent forgetting across a restart: two
separate processes, no session attached.

Run from the repo root:
    python worked_examples/ch03/amnesia_demo.py
(spawns itself twice, once per phase)
"""

import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).parent

TELL = "My home server is called walnut and it runs Debian."
ASK = "What is my home server called?"


def phase(message: str) -> None:
    from myclaw.agent import AgentLoop, PermissionGate
    from myclaw.providers import GeminiProvider
    from myclaw.tools import default_registry

    def show(kind, data):
        if kind == "call":
            call = data["call"]
            args = str(call.args)[:80]
            print(f"  [tool] {call.name} {args}")
        elif kind == "trip":
            print(f"  [breaker] {data['reason']}")

    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=lambda prompt: "n"),
        system_prompt=(
            "You are MyClaw, a personal assistant running on the "
            "owner's machine. Keep replies short."
        ),
        on_event=show,
    )
    stats = agent.run(message)
    print(f"you> {message}")
    print(f"myclaw> {agent.last_reply}")
    print(
        f"  prompt={stats.usage.prompt} total={stats.usage.total} "
        f"history={len(agent.history)} messages"
    )


def main() -> None:
    lines = [
        "=== ch3 worked example: restart amnesia (no session) ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "--- process 1 (the fact is stated, then the process exits) ---",
    ]
    for label, message in (("1", TELL), ("2", ASK)):
        result = subprocess.run(
            [sys.executable, __file__, message],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=HERE.parents[1],
        )
        if label == "2":
            lines.append(
                "--- process 2 (a fresh process, same code) ---"
            )
        lines.append(result.stdout.rstrip())
        if result.returncode != 0:
            lines.append(f"STDERR: {result.stderr[-500:]}")
        lines.append("")
    text = "\n".join(lines)
    (HERE / "amnesia_demo.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        phase(sys.argv[1])
    else:
        main()

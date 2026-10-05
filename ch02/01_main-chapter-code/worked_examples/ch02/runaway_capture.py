"""Capture a genuine runaway loop and the circuit breaker stopping it.

The setup: a job-status file that never changes. The user asks the
agent to keep checking until the job is done, which a status file that
always says RUNNING turns into an infinite polling loop. The breaker's
repeat detector trips when the same call is repeated three times.

Run from the repo root:
    python worked_examples/ch02/runaway_capture.py
"""

import json
import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw.agent import (  # noqa: E402
    AgentLoop,
    CircuitBreaker,
    PermissionGate,
)
from myclaw.providers import GeminiProvider  # noqa: E402
from myclaw.tools import default_registry  # noqa: E402

HERE = Path(__file__).parent
DEMO = HERE / "demo_home"


def main() -> None:
    DEMO.mkdir(exist_ok=True)
    (DEMO / "job.status").write_text(
        "state=RUNNING progress=41%\n", encoding="utf-8"
    )
    os.chdir(DEMO)

    events = []
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(
            policies={"exec": "record", "read_file": "record"},
            allowlist_path=DEMO / "allowlist.json",
        ),
        breaker=CircuitBreaker(max_iterations=12, max_repeats=3),
        system_prompt=(
            "You are MyClaw, a personal AI assistant running on your "
            "owner's home server. Act with the provided tools. Answer "
            "concisely."
        ),
        on_event=lambda kind, data: events.append((kind, data)),
    )
    stats = agent.run(
        "check job.status and keep re-checking until it says DONE, "
        "then tell me"
    )

    lines = [
        "=== ch2 worked example: runaway loop vs circuit breaker ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {agent.provider.model}",
        "[user -> agent] check job.status and keep re-checking until "
        "it says DONE, then tell me",
        "",
    ]
    for kind, data in events:
        if kind == "call":
            call = data["call"]
            lines.append(
                f"[model call] {call.name} "
                f"{json.dumps(call.args)}"
            )
        elif kind == "result":
            lines.append(
                f"  -> {json.dumps(data['result'])[:120]}"
            )
        elif kind == "trip":
            lines.append(f"[BREAKER TRIPPED] {data['reason']}")
    lines += [
        "",
        "=== totals ===",
        f"model_calls: {stats.model_calls}",
        f"tool_runs: {stats.tool_runs}",
        f"total_tokens: {stats.usage.total}",
        f"latency_s: {round(stats.latency_s, 1)}",
        f"final_reply: {agent.last_reply!r}",
    ]
    (HERE / "runaway_capture.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

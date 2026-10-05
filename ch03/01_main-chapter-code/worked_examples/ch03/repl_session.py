"""Drive the real REPL (python -m myclaw) over stdin and capture
the transcript. Two scripted sessions:

    python worked_examples/ch03/repl_session.py commands
    python worked_examples/ch03/repl_session.py milestone
"""

import os
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

HERE = Path(__file__).parent
ROOT = HERE.parents[1]

SCRIPTS = {
    "commands": [
        "/status",
        "What is my home server called?",
        "/export worked_examples/ch03/export_demo.md",
        "/new",
        "/status",
        "/quit",
    ],
    "milestone": [
        "Remember this: my sister Mira's birthday is on "
        "12 October.",
        "/new",
        "When is Mira's birthday?",
        "/quit",
    ],
    "recall": [
        "Which port does Grafana run on, on walnut?",
        "/quit",
    ],
}


def main(which: str) -> None:
    feed = "\n".join(SCRIPTS[which]) + "\n"
    env = dict(os.environ)
    env["MYCLAW_HOME"] = str(HERE / "home")
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-m", "myclaw"],
        input=feed,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=env,
        timeout=600,
    )
    lines = [
        f"=== ch3 worked example: REPL session ({which}) ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "input lines: " + " | ".join(SCRIPTS[which]),
        "",
        result.stdout.rstrip(),
    ]
    if result.returncode not in (0, None) or result.stderr:
        lines.append(f"STDERR: {result.stderr[-800:]}")
    text = "\n".join(lines)
    (HERE / f"repl_{which}.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main(sys.argv[1])

"""Run the real ToolRegistry against three bad calls and one good
one, capturing the exact error dicts the model would see.

Run from the repo root:
    python worked_examples/ch02/registry_demo.py
"""

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch02" / "01_main-chapter-code"))

from myclaw.providers import ToolCall  # noqa: E402
from myclaw.tools import default_registry  # noqa: E402

HERE = Path(__file__).parent

CALLS = [
    ToolCall(name="delete_file", args={"path": "notes.txt"}),
    ToolCall(name="read_file", args={}),
    ToolCall(name="read_file", args={"path": 42}),
    ToolCall(name="read_file", args={"path": "no_such_file.txt"}),
]


def main() -> None:
    registry = default_registry()
    lines = [
        "=== ch2 worked example: registry validation errors ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    for call in CALLS:
        result = registry.execute(call)
        lines += [
            "",
            f">>> registry.execute(ToolCall(name={call.name!r}, "
            f"args={call.args!r}))",
            json.dumps(result),
        ]
    (HERE / "registry_demo.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

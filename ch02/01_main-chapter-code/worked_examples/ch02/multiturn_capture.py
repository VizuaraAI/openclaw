"""Capture the multi-turn worked example: three turns through
GeminiProvider, showing how resending history grows the prompt.

Run from the repo root:
    python worked_examples/ch02/multiturn_capture.py
"""

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw.providers import GeminiProvider  # noqa: E402

HERE = Path(__file__).parent

TURNS = [
    "My home server is called walnut and it runs Debian.",
    "What is my server called?",
    "Write a one-line motd for it, mentioning its OS.",
]


def main() -> None:
    provider = GeminiProvider()
    history = []
    rows = []
    transcript = [
        "=== ch2 worked example: multi-turn history ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {provider.model}",
    ]
    for i, text in enumerate(TURNS, 1):
        history.append({"role": "user", "content": text})
        response = provider.generate(history)
        history.append(response.message)
        usage = response.usage
        rows.append(
            {
                "turn": i,
                "user": text,
                "reply": response.text,
                "prompt_tokens": usage.prompt,
                "thoughts_tokens": usage.thoughts,
                "output_tokens": usage.output,
                "total_tokens": usage.total,
                "latency_s": response.latency_s,
                "history_messages": len(history),
            }
        )
        transcript += [
            "",
            f"[turn {i}] you> {text}",
            f"[turn {i}] model> {response.text}",
            f"  prompt={usage.prompt} thoughts={usage.thoughts} "
            f"output={usage.output} total={usage.total} "
            f"latency={response.latency_s}s "
            f"history={len(history)} messages",
        ]
    (HERE / "multiturn.json").write_text(
        json.dumps(rows, indent=2), encoding="utf-8"
    )
    (HERE / "multiturn.txt").write_text(
        "\n".join(transcript) + "\n", encoding="utf-8"
    )
    print("\n".join(transcript))


if __name__ == "__main__":
    main()

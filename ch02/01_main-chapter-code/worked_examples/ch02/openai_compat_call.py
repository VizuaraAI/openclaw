"""Capture the OpenAI-compatibility worked example: the same Gemini
model called through Google's OpenAI-compatible endpoint, using
OpenAICompatProvider unchanged.

Run from the repo root:
    python worked_examples/ch02/openai_compat_call.py
"""

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw import config  # noqa: E402
from myclaw.providers import OpenAICompatProvider  # noqa: E402

HERE = Path(__file__).parent

BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
QUESTION = "In one sentence, what does HTTP status code 429 mean?"


def main() -> None:
    provider = OpenAICompatProvider(
        base_url=BASE,
        model=config.CHEAP_MODEL,
        api_key=config.load_gemini_keys()[0],
    )
    response = provider.generate(
        [{"role": "user", "content": QUESTION}]
    )
    lines = [
        "=== ch2 worked example: OpenAI-compatible endpoint ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"base_url: {BASE}",
        f"model: {provider.model}",
        f"question: {QUESTION}",
        f"reply: {response.text}",
        f"usage: prompt={response.usage.prompt} "
        f"output={response.usage.output} "
        f"total={response.usage.total}",
        f"finish_reason: {response.finish_reason}",
        f"latency_s: {response.latency_s}",
    ]
    (HERE / "openai_compat_call.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

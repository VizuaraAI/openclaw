"""Capture chapter 2's first worked example: one raw generateContent
call with httpx, request and response saved byte-for-byte.

Run from the repo root:
    python worked_examples/ch02/raw_call.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch02" / "01_main-chapter-code"))

from myclaw import config

HERE = Path(__file__).parent

QUESTION = "In one sentence, what does HTTP status code 429 mean?"


def main() -> None:
    key = config.load_gemini_keys()[0]
    url = (
        f"{config.GEMINI_BASE_URL}/models/"
        f"{config.DEFAULT_MODEL}:generateContent"
    )
    payload = {
        "contents": [
            {"role": "user", "parts": [{"text": QUESTION}]}
        ]
    }
    start = time.perf_counter()
    response = httpx.post(
        url,
        headers={"x-goog-api-key": key},
        json=payload,
        timeout=120.0,
    )
    latency = time.perf_counter() - start
    response.raise_for_status()
    data = response.json()

    (HERE / "raw_call_request.json").write_text(
        json.dumps({"url": url, "body": payload}, indent=2),
        encoding="utf-8",
    )
    (HERE / "raw_call_response.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    lines = [
        "=== ch2 worked example: one raw generateContent call ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {config.DEFAULT_MODEL}",
        f"url: {url}",
        f"question: {QUESTION}",
        f"latency_s: {latency:.2f}",
        f"status_code: {response.status_code}",
        "response_json:",
        json.dumps(data, indent=2),
    ]
    (HERE / "raw_call.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

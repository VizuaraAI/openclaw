"""Capture the SSE streaming worked example: raw wire lines, per-chunk
arrival times, and the time-to-first-token vs. total-latency numbers.

Run from the repo root:
    python worked_examples/ch02/stream_capture.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch02" / "01_main-chapter-code"))

from myclaw import config  # noqa: E402

HERE = Path(__file__).parent

PROMPT = (
    "In about 120 words, explain why a chat interface feels faster "
    "when the reply is streamed token by token."
)


def main() -> None:
    model = (
        config.CHEAP_MODEL
        if "--cheap" in sys.argv
        else config.DEFAULT_MODEL
    )
    suffix = "_flash" if "--cheap" in sys.argv else ""
    key = config.load_gemini_keys()[0]
    url = (
        f"{config.GEMINI_BASE_URL}/models/"
        f"{model}:streamGenerateContent?alt=sse"
    )
    payload = {
        "contents": [{"role": "user", "parts": [{"text": PROMPT}]}]
    }

    chunks = []
    raw_lines = []
    text = ""
    start = time.perf_counter()
    with httpx.stream(
        "POST",
        url,
        headers={"x-goog-api-key": key},
        json=payload,
        timeout=120.0,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            elapsed = time.perf_counter() - start
            if line:
                raw_lines.append(line)
            if not line.startswith("data: "):
                continue
            event = json.loads(line[len("data: ") :])
            piece = "".join(
                part.get("text", "")
                for part in event["candidates"][0]["content"].get(
                    "parts", []
                )
            )
            chunks.append(
                {
                    "t": round(elapsed, 3),
                    "chars": len(piece),
                    "text": piece,
                    "usage": event.get("usageMetadata", {}),
                }
            )
            text += piece
    total = time.perf_counter() - start

    text_chunks = [c for c in chunks if c["chars"]]
    first_token = text_chunks[0]["t"] if text_chunks else None
    summary = {
        "model": model,
        "prompt": PROMPT,
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "events_total": len(chunks),
        "events_with_text": len(text_chunks),
        "time_to_first_text_s": first_token,
        "total_s": round(total, 2),
        "final_usage": chunks[-1]["usage"] if chunks else {},
        "reply_chars": len(text),
    }
    (HERE / f"stream_chunks{suffix}.json").write_text(
        json.dumps(
            {"summary": summary, "chunks": chunks}, indent=2
        ),
        encoding="utf-8",
    )
    lines = [
        "=== ch2 worked example: SSE streaming ===",
        *(f"{k}: {v}" for k, v in summary.items()),
        "",
        "first raw SSE lines on the wire (verbatim):",
        *(
            (ln[:120] + (" [...]" if len(ln) > 120 else ""))
            for ln in raw_lines[:3]
        ),
        "",
        "chunk arrival (t seconds -> chars):",
        *(
            f"  t={c['t']:>6.3f}  +{c['chars']} chars"
            for c in chunks
        ),
        "",
        "assembled reply:",
        text,
    ]
    (HERE / f"stream_capture{suffix}.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

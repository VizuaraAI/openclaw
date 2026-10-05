"""Capture one raw Gemini embedding call: request shape, response
shape, vector length, norm, and token usage.

Run from the repo root:
    python worked_examples/ch03/embed_call.py
"""

import json
import math
import sys
import time
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw import config  # noqa: E402

HERE = Path(__file__).parent

TEXT = "The home server is called walnut and it runs Debian."


def main() -> None:
    url = (
        f"{config.GEMINI_BASE_URL}/models/"
        f"{config.EMBED_MODEL}:embedContent"
    )
    payload = {
        "content": {"parts": [{"text": TEXT}]},
        "embedContentConfig": {
            "outputDimensionality": config.EMBED_DIM
        },
    }
    key = config.load_gemini_keys()[0]
    start = time.perf_counter()
    response = httpx.post(
        url,
        headers={"x-goog-api-key": key},
        json=payload,
        timeout=30.0,
    )
    latency = time.perf_counter() - start
    lines = [
        "=== ch3 worked example: one raw embedding call ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {config.EMBED_MODEL}",
        f"POST {url.replace(key, 'KEY')}",
        "request body:",
        json.dumps(payload, indent=2),
        f"HTTP {response.status_code}  latency {latency:.2f}s",
    ]
    if response.status_code != 200:
        lines.append(response.text[:2000])
    else:
        data = response.json()
        values = data["embedding"]["values"]
        norm = math.sqrt(sum(v * v for v in values))
        lines += [
            "response keys: " + ", ".join(data.keys()),
            f"embedding.values length: {len(values)}",
            "first 5 values: "
            + ", ".join(f"{v:.5f}" for v in values[:5]),
            f"vector norm: {norm:.6f}",
            "usageMetadata: "
            + json.dumps(data.get("usageMetadata", {})),
        ]
    text = "\n".join(lines) + "\n"
    (HERE / "embed_call.txt").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

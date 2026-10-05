"""Try to capture a genuine 429 and the provider's retry path.

Fires many tiny generateContent requests in parallel threads until one
returns 429 (captured verbatim), while a GeminiProvider.generate call
runs in the middle of the burst so its rotate-and-retry handling can
be captured from its own printed output.

Run from the repo root:
    python worked_examples/ch02/burst_429.py
"""

import contextlib
import io
import json
import sys
import threading
import time
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw import config  # noqa: E402
from myclaw.providers import GeminiProvider  # noqa: E402

HERE = Path(__file__).parent
N_THREADS = 32
N_PER_THREAD = 8

url = (
    f"{config.GEMINI_BASE_URL}/models/"
    f"{config.DEFAULT_MODEL}:generateContent"
)
payload = {
    "contents": [
        {"role": "user", "parts": [{"text": "Reply with: ok"}]}
    ]
}

lock = threading.Lock()
tally = {"ok": 0, "429": 0, "other": 0}
first_429: dict = {}


def worker(key: str) -> None:
    for _ in range(N_PER_THREAD):
        try:
            r = httpx.post(
                url,
                headers={"x-goog-api-key": key},
                json=payload,
                timeout=60.0,
            )
        except httpx.HTTPError:
            with lock:
                tally["other"] += 1
            continue
        with lock:
            if r.status_code == 200:
                tally["ok"] += 1
            elif r.status_code == 429:
                tally["429"] += 1
                if not first_429:
                    first_429["status"] = r.status_code
                    first_429["body"] = r.text
            else:
                tally["other"] += 1


def main() -> None:
    key = config.load_gemini_keys()[0]
    threads = [
        threading.Thread(target=worker, args=(key,))
        for _ in range(N_THREADS)
    ]
    start = time.time()
    for t in threads:
        t.start()

    time.sleep(2.0)
    provider = GeminiProvider()
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        response = provider.generate(
            [{"role": "user", "content": "Reply with: ok"}]
        )
    for t in threads:
        t.join()
    elapsed = time.time() - start

    lines = [
        "=== ch2 worked example: 429 burst ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {config.DEFAULT_MODEL}",
        f"requests: {N_THREADS * N_PER_THREAD} across "
        f"{N_THREADS} threads in {elapsed:.0f}s",
        f"tally: {json.dumps(tally)}",
        "",
        "provider.generate during the burst printed:",
        printed.getvalue().rstrip() or "(nothing: no 429 seen)",
        f"provider reply: {response.text!r}",
        "",
        "first 429 body (verbatim):"
        if first_429
        else "no 429 was returned during this burst",
        first_429.get("body", ""),
    ]
    (HERE / "burst_429.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

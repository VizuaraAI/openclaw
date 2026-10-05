"""Exercise GeminiProvider's key-rotation path with a SIMULATED 429.

A real 429 could not be captured on this billed key: see
burst_429.txt (256 requests in 33 s, every one answered 200). This
harness stubs httpx.post so the first attempt returns a canned 429
(the JSON shape the API documents) and the second attempt returns a
canned 200. The provider code under test is the real, unmodified
GeminiProvider._post.

Run from the repo root:
    python worked_examples/ch02/rotation_demo.py
"""

import contextlib
import io
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import httpx  # noqa: E402

from myclaw import providers  # noqa: E402

HERE = Path(__file__).parent

BODY_429 = {
    "error": {
        "code": 429,
        "message": "Resource has been exhausted (e.g. check quota).",
        "status": "RESOURCE_EXHAUSTED",
    }
}
BODY_200 = {
    "candidates": [
        {
            "content": {
                "parts": [{"text": "ok"}],
                "role": "model",
            },
            "finishReason": "STOP",
        }
    ],
    "usageMetadata": {
        "promptTokenCount": 5,
        "candidatesTokenCount": 1,
        "totalTokenCount": 6,
    },
}


class StubPost:
    def __init__(self):
        self.calls = []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append(headers["x-goog-api-key"])
        status = 429 if len(self.calls) == 1 else 200
        body = BODY_429 if status == 429 else BODY_200
        return httpx.Response(
            status_code=status,
            headers={"retry-after": "1"} if status == 429 else {},
            json=body,
            request=httpx.Request("POST", url),
        )


def main() -> None:
    stub = StubPost()
    real_post = httpx.post
    httpx.post = stub
    try:
        provider = providers.GeminiProvider(
            keys=["KEY_A_redacted", "KEY_B_redacted"]
        )
        start = time.perf_counter()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            response = provider.generate(
                [{"role": "user", "content": "Reply with: ok"}]
            )
        elapsed = time.perf_counter() - start
    finally:
        httpx.post = real_post

    lines = [
        "=== ch2 worked example: key rotation on a simulated 429 ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "note: 429 is SIMULATED (stubbed httpx.post); the provider",
        "code under test is the real GeminiProvider._post. A real 429",
        "could not be provoked on the billed key (see burst_429.txt).",
        "",
        "canned 429 body served to the provider:",
        json.dumps(BODY_429, indent=2),
        "",
        "the provider printed:",
        printed.getvalue().rstrip(),
        "",
        f"keys used, in order: {stub.calls}",
        f"reply after rotation: {response.text!r}",
        f"elapsed_s (includes the 1 s Retry-After wait): "
        f"{elapsed:.1f}",
    ]
    (HERE / "rotation_demo.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print("\n".join(lines))


if __name__ == "__main__":
    main()

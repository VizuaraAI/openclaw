"""Demonstrate key rotation on a dead key, against the live API.

The provider is given two keys: a syntactically plausible but
invalid key first, and a working key second. Gemini answers the
dead key with HTTP 400 "API key not valid" (not 401 or 403), so
this exercises the dead-key branch of GeminiProvider._post: rotate
immediately, no backoff wait.

Keys are never printed; the transcript shows redacted labels only.
"""

import contextlib
import io
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from myclaw import config
from myclaw.providers import GeminiProvider

DEAD_KEY = "AIza-dead-key-for-this-demo"


def main() -> None:
    real_key = config.load_gemini_keys()[0]
    provider = GeminiProvider(keys=[DEAD_KEY, real_key])
    lines = []
    lines.append("keys configured, in order: "
                 "['DEAD_KEY_redacted', 'GOOD_KEY_redacted']")
    lines.append("")
    provider_output = io.StringIO()
    start = time.perf_counter()
    with contextlib.redirect_stdout(provider_output):
        response = provider.generate(
            [{"role": "user", "content": "Reply with the word ok."}]
        )
    elapsed = time.perf_counter() - start
    lines.append("the provider printed:")
    lines.append(provider_output.getvalue().rstrip())
    lines.append("")
    lines.append(f"reply after rotation: {response.text.strip()!r}")
    lines.append(f"elapsed_s (no backoff wait on a dead key): "
                 f"{elapsed:.1f}")
    text = "\n".join(lines) + "\n"
    print(text)
    (Path(__file__).parent / "dead_key_demo.txt").write_text(
        text, encoding="utf-8"
    )


if __name__ == "__main__":
    main()

"""A minimal terminal chat around GeminiProvider: multi-turn history,
no tools yet. This is the chapter's chat-v0 listing; pipe lines into
it to capture a session:

    echo "hi" | python worked_examples/ch02/chat_v0.py
"""

import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch02" / "01_main-chapter-code"))

from myclaw.providers import GeminiProvider


def main() -> None:
    provider = GeminiProvider()
    history = []
    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            break
        if not sys.stdin.isatty():
            print(line)
        if not line or line == "/quit":
            break
        history.append({"role": "user", "content": line})
        response = provider.generate(history)
        history.append(response.message)
        print(f"model> {response.text}")
        print(
            f"  (prompt: {response.usage.prompt} tokens, "
            f"total: {response.usage.total}, "
            f"{response.latency_s:.1f}s)"
        )


if __name__ == "__main__":
    main()

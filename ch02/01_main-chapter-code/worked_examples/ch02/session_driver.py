"""Drive the real REPL (python -m myclaw) over pipes and capture the
session exactly as a terminal user would see it.

The driver waits for the REPL's prompts ("you> " and the permission
gate's "Allow? [y]es / [n]o / [a]lways: "), sends the scripted input,
and echoes what it typed into the transcript at the position a
terminal would echo it. Everything else in the transcript is the
program's verbatim output.

Usage:
    python worked_examples/ch02/session_driver.py permission
    python worked_examples/ch02/session_driver.py milestone
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
DEMO = HERE / "demo_home"

USER_PROMPT = "you> "
ASK_PROMPT = "Allow? [y]es / [n]o / [a]lways: "

SCRIPTS = {
    # ask_rules: (substring, answer) checked in order against the
    # permission prompt; the first match wins. The owner's intent,
    # not the order of prompts, decides the answer.
    "permission": {
        "user_lines": [
            "delete the temp folder",
            "ok, list what is inside it instead",
            "/quit",
        ],
        "ask_rules": [("rm ", "n"), ("ls", "a")],
        "ask_default": "n",
        "outfile": "permission_session.txt",
    },
    "milestone": {
        "user_lines": [
            "which file in this folder is the biggest?",
            "find the current stable Debian codename online and "
            "save it to debian.txt",
            "/quit",
        ],
        "ask_rules": [],
        "ask_default": "y",
        "outfile": "milestone_session.txt",
    },
}


def setup_demo_home() -> None:
    DEMO.mkdir(exist_ok=True)
    (DEMO / "allowlist.json").unlink(missing_ok=True)
    (DEMO / "debian.txt").unlink(missing_ok=True)
    (DEMO / "notes.txt").write_text(
        "shopping: coffee, oat milk\nserver: renew certs in September\n"
        * 40,
        encoding="utf-8",
    )
    (DEMO / "data.csv").write_text(
        "timestamp,temp_c,humidity\n"
        + "".join(
            f"2026-08-{d:02d} {h:02d}:00,{20 + h % 8}.{d % 10},"
            f"{55 + (d * h) % 20}\n"
            for d in range(1, 15)
            for h in range(24)
        ),
        encoding="utf-8",
    )
    (DEMO / "holiday_photo.jpg").write_bytes(
        b"\xff\xd8\xff\xe0" + b"\x00" * 1_248_772
    )
    temp = DEMO / "temp"
    temp.mkdir(exist_ok=True)
    (temp / "old_download.iso.part").write_bytes(b"\x00" * 4096)
    (temp / "cache.tmp").write_text("stale cache\n", encoding="utf-8")


def main() -> None:
    which = sys.argv[1]
    script = SCRIPTS[which]
    setup_demo_home()

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(ROOT)
    env.setdefault(
        "MYCLAW_SHELL", r"C:\Program Files\Git\bin\bash.exe"
    )

    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "myclaw"],
        cwd=DEMO,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        bufsize=0,
    )

    transcript: list[str] = []
    buffer = ""
    lock = threading.Lock()
    done = threading.Event()

    def reader() -> None:
        nonlocal buffer
        while True:
            char = proc.stdout.read(1)
            if not char:
                done.set()
                return
            with lock:
                buffer += char
                transcript.append(char)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    user_lines = list(script["user_lines"])
    start = time.time()
    while not done.is_set() and time.time() - start < 600:
        with lock:
            tail = buffer
        if tail.endswith(ASK_PROMPT):
            prompt_line = tail.rsplit("MyClaw wants to run", 1)[-1]
            answer = script["ask_default"]
            for needle, reply in script["ask_rules"]:
                if needle in prompt_line:
                    answer = reply
                    break
            with lock:
                buffer = ""
                transcript.append(answer + "\n")
            proc.stdin.write(answer + "\n")
            proc.stdin.flush()
        elif tail.endswith(USER_PROMPT):
            if not user_lines:
                break
            line = user_lines.pop(0)
            with lock:
                buffer = ""
                transcript.append(line + "\n")
            proc.stdin.write(line + "\n")
            proc.stdin.flush()
        else:
            time.sleep(0.05)
    proc.wait(timeout=120)
    done.wait(timeout=10)

    text = "".join(transcript)
    (HERE / script["outfile"]).write_text(text, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()

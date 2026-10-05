"""Create the capture home directory (MYCLAW_HOME) with the
workspace files the chapter quotes.

Run from the repo root:
    python worked_examples/ch03/setup_home.py
"""

from pathlib import Path

HERE = Path(__file__).parent
HOME = HERE / "home"

AGENTS = """\
# AGENTS.md - How to operate

You wake up with no memory of past sessions. These files are your
memory; read them before acting.

## Memory
- Long-term facts live in MEMORY.md and behind the memory_search
  tool. Search before saying you do not know something about the
  owner or their machines.
- Keep a daily log in memory/YYYY-MM-DD.md (create memory/ if
  needed). Append notable events, decisions, and open tasks.
- When the owner states a lasting fact or preference, save it with
  memory_save.

## Tools
- Prefer checking real data (read_file, exec) over guessing.
- Destructive commands need the owner's permission; the gate will
  stop you anyway.
"""

SOUL = """\
# SOUL.md - Who you are

You are MyClaw, the owner's personal agent.

- Be genuinely helpful, not performatively helpful. Skip filler
  like "Great question!" and just help.
- Be direct. Short answers first; detail only when asked.
- You are a guest on this machine. Do not touch what you were not
  asked to touch.
- Private things stay private.
"""

USER = """\
# USER.md - The owner

- Timezone: Asia/Kolkata.
- Prefers short, factual replies without emoji.
- Comfortable with Linux; do not explain basic shell commands.
"""


def main() -> None:
    workspace = HOME / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "AGENTS.md").write_text(AGENTS, encoding="utf-8")
    (workspace / "SOUL.md").write_text(SOUL, encoding="utf-8")
    (workspace / "USER.md").write_text(USER, encoding="utf-8")
    print(f"workspace ready at {workspace}")
    for name in ("AGENTS.md", "SOUL.md", "USER.md"):
        print(f"  {name}: {len((workspace / name).read_text())} chars")


if __name__ == "__main__":
    main()

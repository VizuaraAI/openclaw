"""Create the capture home (MYCLAW_HOME) that the chapter 3 scripts
use, with the workspace files from ch03/01_main-chapter-code/workspace.

Run from the repo root:
    python worked_examples/ch03/setup_home.py
"""

from pathlib import Path

HERE = Path(__file__).parent
HOME = HERE / "home"
SOURCE = HERE.parents[1] / "ch03" / "01_main-chapter-code" / "workspace"


def main() -> None:
    workspace = HOME / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    memory = (workspace / "memory").resolve().as_posix()
    for name in ("AGENTS.md", "SOUL.md", "USER.md"):
        text = (SOURCE / name).read_text(encoding="utf-8")
        # The daily log goes to this home, not to ~/.myclaw, so a
        # capture run never writes to the real home directory.
        text = text.replace("~/.myclaw/workspace/memory", memory)
        (workspace / name).write_text(text, encoding="utf-8")
    print(f"workspace ready at {workspace}")


if __name__ == "__main__":
    main()

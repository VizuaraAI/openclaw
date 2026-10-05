"""Capture one real compaction cycle end to end: a conversation
grows past the (deliberately lowered) context window, the silent
memory flush fires, the older half is summarized by CHEAP_MODEL,
and five follow-up questions probe what the summary kept.

Run from the repo root:
    python worked_examples/ch03/compaction_run.py
"""

import json
import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HERE = Path(__file__).parent
os.environ["MYCLAW_HOME"] = str(HERE / "home")

from myclaw import config  # noqa: E402
from myclaw.agent import AgentLoop, PermissionGate  # noqa: E402
from myclaw.providers import GeminiProvider  # noqa: E402
from myclaw.repl import SYSTEM_PROMPT  # noqa: E402
from myclaw.sessions import (  # noqa: E402
    Session,
    SessionStore,
    maintain,
)
from myclaw.tools import default_registry  # noqa: E402

INVENTORY = """\
walnut disk inventory (updated 2026-08-14)
bay 1: WD40EFPX 4TB, serial WX-9083, SMART clean
bay 2: WD40EFPX 4TB, serial WX-2214, SMART clean
bay 3: ST4000VN006 4TB, serial ZW-4471, SMART: 12 reallocated
       sectors and rising - considered FAILING, replace soon
usb:   backup disk, 8TB, serial B7-3310, SMART clean
"""

TURNS = [
    "My home server walnut backs up nightly at 02:00 to an "
    "external USB disk.",
    "Read worked_examples/ch03/home/notes/disk_inventory.txt and "
    "tell me which disk is failing.",
    "I ordered 32 GB of ECC RAM for walnut. It cost 142 euros.",
    "The router admin page is at 192.168.1.1 and the guest wifi "
    "is called chestnut-guest.",
    "Explain RAID 1 versus RAID 5 for a small home server in "
    "about 300 words.",
    "On Saturday I plan to move the photo archive to the new 4 TB "
    "disk in bay 1.",
    "What smartctl invocation should I use to watch the failing "
    "disk? Explain the flags in about 300 words.",
    "Explain how a systemd timer differs from a cron entry, in "
    "about 300 words.",
    "Suggest rsync flags for the photo archive move and explain "
    "each flag in about 300 words.",
    "Should the backup disk be ext4 or btrfs? Give the trade-off "
    "in about 300 words.",
    "Explain what SMART reallocated sectors actually are, in "
    "about 300 words.",
    "How would I size a UPS for walnut? About 300 words.",
    "Write a morning checklist for the day of the disk swap, with "
    "a sentence of reasoning per item.",
    "What should I monitor in the first week after the RAM "
    "upgrade? About 300 words.",
    "Explain LVM snapshots and when they help, in about 300 "
    "words.",
    "Compare borg and restic for my nightly backup, in about 300 "
    "words.",
    "Explain SMART short versus long self-tests, in about 300 "
    "words.",
    "Explain the 3-2-1 backup rule and how walnut measures up, in "
    "about 300 words.",
    "Explain RAID scrubbing and how often to run it, in about 300 "
    "words.",
    "Explain SSH key versus password authentication for walnut, "
    "in about 300 words.",
    "Explain what inode exhaustion is and how to detect it, in "
    "about 300 words.",
    "Draft a six-line backup policy note for walnut.",
]

PROBES = [
    "What was the serial number of the failing disk?",
    "How much did the RAM cost, exactly?",
    "What is the guest wifi network called?",
    "What was the serial number of the USB backup disk?",
    "Which exact rsync flags did you suggest for the photo "
    "archive move?",
]


def main() -> None:
    notes_dir = HERE / "home" / "notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    (notes_dir / "disk_inventory.txt").write_text(
        INVENTORY, encoding="utf-8"
    )

    store = SessionStore()
    session = Session(store, "s-compaction-demo",
                      context_window=8_000)
    agent = AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=lambda prompt: "y"),
        system_prompt=SYSTEM_PROMPT,
        session=session,
    )
    summarizer = GeminiProvider(model=config.CHEAP_MODEL)
    workspace_dir = HERE / "home" / "workspace"

    limit = int(session.context_window * config.COMPACT_AT)
    out = [
        "=== ch3 worked example: one real compaction cycle ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"model: {agent.provider.model}  "
        f"summarizer: {summarizer.model}",
        f"context_window: {session.context_window} (lowered for "
        "the demo; the real window is 1,048,576)",
        f"compaction threshold: {limit}  flush from: "
        f"{limit - config.FLUSH_MARGIN_TOKENS}",
        "",
    ]
    rows = []
    compacted_at = None
    for i, text in enumerate(TURNS, 1):
        est_before = session.meter.estimate()
        stats = agent.run(text)
        reply = agent.last_reply.replace("\n", " ")
        out.append(
            f"[turn {i:>2}] est {est_before:>5} -> prompt "
            f"{stats.usage.prompt:>5}, est after "
            f"{session.meter.estimate():>5} | you> {text[:60]}"
        )
        out.append(f"          myclaw> {reply[:120]}")
        notes = maintain(agent, session, summarizer,
                         workspace_dir)
        for note in notes:
            out.append(f"  [session] {note}")
            if note.startswith("compacted"):
                compacted_at = i
        rows.append(
            {
                "turn": i,
                "user": text,
                "reply": agent.last_reply,
                "prompt_tokens": stats.usage.prompt,
                "total_tokens": stats.usage.total,
                "est_after": session.meter.estimate(),
                "maintain": notes,
            }
        )
        if compacted_at:
            break

    out.append("")
    daily = workspace_dir / "memory" / (
        time.strftime("%Y-%m-%d") + ".md"
    )
    if daily.exists():
        out.append(f"--- {daily.name} written by the flush ---")
        out.append(daily.read_text(encoding="utf-8"))

    events = store.read("s-compaction-demo")
    for event in events:
        if event["type"] == "compaction":
            out.append("--- the compaction event (from the "
                       "session file) ---")
            out.append(
                json.dumps(
                    {k: v for k, v in event.items()
                     if k != "summary"},
                )
            )
            out.append("summary text:")
            out.append(event["summary"])
            out.append("")

    out.append("--- probes after compaction ---")
    for probe in PROBES:
        est_before = session.meter.estimate()
        stats = agent.run(probe)
        out.append(f"you> {probe}")
        out.append(
            f"myclaw> {agent.last_reply}"
        )
        out.append(
            f"  (prompt={stats.usage.prompt}, was ~{est_before} "
            "estimated)"
        )
        rows.append(
            {
                "probe": probe,
                "reply": agent.last_reply,
                "prompt_tokens": stats.usage.prompt,
            }
        )

    text = "\n".join(out)
    (HERE / "compaction_run.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    (HERE / "compaction_run.json").write_text(
        json.dumps(rows, indent=2), encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

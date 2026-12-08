"""Capture semantic memory search: save ten real memories, then
run queries where vector search wins, where keyword search wins,
where the hybrid merges both, where retrieval returns something
irrelevant, and where recency breaks a tie.

Run from the repo root:
    python worked_examples/ch03/memory_search_demo.py
"""

import os
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ch03" / "01_main-chapter-code"))

HERE = Path(__file__).parent
os.environ["MYCLAW_HOME"] = str(HERE / "home")

from myclaw.memory import MemoryStore  # noqa: E402

MEMORIES = [
    "The home server is called walnut and runs Debian 12.",
    "walnut stores the family photo archive on the 4 TB disk "
    "in bay 1.",
    "Nightly backups run at 02:00 to an 8 TB external USB disk.",
    "The owner prefers short, factual replies without emoji.",
    "The guest wifi network is called chestnut-guest.",
    "The router's admin page is at 192.168.1.1.",
    "The failing disk in bay 3 has serial ZW-4471.",
    "The owner's laptop is a ThinkPad running Fedora.",
    "Grafana runs on walnut at port 3000 behind nginx.",
    "The owner's sister Mira visits on the first Sunday of "
    "each month and uses the guest wifi.",
]

QUERIES = [
    ("vector should win (no shared words)",
     "which computer keeps our pictures"),
    ("keyword should win (an exact identifier)",
     "what do we know about ZW-4471"),
    ("both engines contribute",
     "wifi details for Mira's visit"),
    ("nothing relevant exists (honest miss)",
     "what is the dentist's phone number"),
]


def show(store: MemoryStore, query: str) -> list[str]:
    out = [f'query: "{query}"']
    vec = store.vector_search(query, k=3)
    kw = store.keyword_search(query, k=3)
    out.append("  vector-only top 3:")
    for r in vec:
        out.append(
            f"    sim={r['similarity']:.3f}  {r['text'][:60]}"
        )
    if kw:
        out.append("  keyword-only top 3:")
        for r in kw:
            out.append(
                f"    matched={r['matched']:.2f}  {r['text'][:60]}"
            )
    else:
        out.append("  keyword-only: no matches")
    out.append("  hybrid top 3:")
    for r in store.search(query, k=3):
        out.append(
            f"    score={r['score']:.3f} "
            f"(vec={r.get('vector', 0):.3f}, "
            f"kw={r.get('keyword', 0):.2f})  {r['text'][:60]}"
        )
    out.append("")
    return out


def main() -> None:
    db = HERE / "home" / "memory.sqlite"
    if db.exists():
        db.unlink()
    store = MemoryStore(db)
    lines = [
        "=== ch3 worked example: hybrid memory search ===",
        f"captured_at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"embedding model: gemini-embedding-2 (768 dims)",
        "",
        f"saving {len(MEMORIES)} memories...",
    ]
    for text in MEMORIES:
        store.save(text, source="demo")
    lines.append(f"saved. store count: {store.count()}")
    lines.append("")
    for label, query in QUERIES:
        lines.append(f"## {label}")
        lines += show(store, query)

    lines.append("## recency breaks a tie")
    old_id = store.save(
        "The owner prefers detailed, chatty replies.",
        source="demo",
    )
    store.db.execute(
        "UPDATE memories SET created_at = ? WHERE id = ?",
        (time.time() - 120 * 86400, old_id),
    )
    store.db.commit()
    lines.append(
        "(an older, contradicting preference was saved and "
        "backdated 120 days)"
    )
    lines += show(store, "how should replies be written")

    text = "\n".join(lines)
    (HERE / "memory_search_demo.txt").write_text(
        text + "\n", encoding="utf-8"
    )
    print(text)


if __name__ == "__main__":
    main()

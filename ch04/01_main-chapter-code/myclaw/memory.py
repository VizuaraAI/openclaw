import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

import httpx
import sqlite_vec

from myclaw import config
from myclaw.tools import Tool, ToolRegistry

BOOTSTRAP_FILES = ("AGENTS.md", "SOUL.md", "USER.md", "MEMORY.md")
MAX_FILE_CHARS = 20_000

HALF_LIFE_DAYS = 30.0
W_VECTOR, W_KEYWORD, W_RECENCY = 0.60, 0.25, 0.15


class Workspace:
    """The folder of Markdown files the agent wakes up to."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or config.home() / "workspace")
        self.root.mkdir(parents=True, exist_ok=True)

    def read(self, name: str) -> str | None:
        path = self.root / name
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + (
                f"\n[{name} truncated at {MAX_FILE_CHARS} characters]"
            )
        return text

    def daily_logs(self, days: int = 2) -> list[tuple[str, str]]:
        """Today's and yesterday's notes, oldest first."""
        out = []
        now = time.time()
        for back in range(days - 1, -1, -1):
            day = time.strftime(
                "%Y-%m-%d", time.localtime(now - back * 86400)
            )
            name = f"memory/{day}.md"
            text = self.read(name)
            if text:
                out.append((name, text))
        return out

    def system_prompt(self, base: str) -> str:
        """Assemble the bootstrap chain into one system prompt."""
        parts = [base]
        for name in BOOTSTRAP_FILES:
            text = self.read(name)
            if text:
                parts.append(f"## {name}\n\n{text}")
        for name, text in self.daily_logs():
            parts.append(f"## {name}\n\n{text}")
        return "\n\n".join(parts)


def embed(text: str, key: str | None = None) -> list[float]:
    """One Gemini embedding, truncated to config.EMBED_DIM values."""
    url = (
        f"{config.GEMINI_BASE_URL}/models/"
        f"{config.EMBED_MODEL}:embedContent"
    )
    key = key or config.load_gemini_keys()[0]
    payload = {
        "content": {"parts": [{"text": text}]},
        "embedContentConfig": {
            "outputDimensionality": config.EMBED_DIM
        },
    }
    response = httpx.post(
        url,
        headers={"x-goog-api-key": key},
        json=payload,
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()["embedding"]["values"]


class MemoryStore:
    """Saved facts in SQLite: exact rows plus a vector index."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        embed_fn: Callable[[str], list[float]] = embed,
    ) -> None:
        path = Path(db_path or config.home() / "memory.sqlite")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            path, check_same_thread=False
        )
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)
        self.embed_fn = embed_fn
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS memories("
            "id INTEGER PRIMARY KEY, "
            "text TEXT NOT NULL, "
            "source TEXT, "
            "created_at REAL NOT NULL)"
        )
        self.db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS vec_memories "
            "USING vec0("
            "memory_id INTEGER PRIMARY KEY, "
            f"embedding float[{config.EMBED_DIM}] "
            "distance_metric=cosine)"
        )

    def save(self, text: str, source: str = "chat") -> int:
        """Store one fact and index its embedding."""
        vector = self.embed_fn(text)
        cur = self.db.execute(
            "INSERT INTO memories(text, source, created_at) "
            "VALUES (?, ?, ?)",
            (text, source, time.time()),
        )
        self.db.execute(
            "INSERT INTO vec_memories(memory_id, embedding) "
            "VALUES (?, ?)",
            (
                cur.lastrowid,
                sqlite_vec.serialize_float32(vector),
            ),
        )
        self.db.commit()
        return cur.lastrowid

    def count(self) -> int:
        row = self.db.execute(
            "SELECT COUNT(*) FROM memories"
        ).fetchone()
        return row[0]

    def _rows(
        self, ids: list[int]
    ) -> dict[int, tuple[str, float]]:
        marks = ",".join("?" for _ in ids)
        rows = self.db.execute(
            "SELECT id, text, created_at FROM memories "
            f"WHERE id IN ({marks})",
            ids,
        ).fetchall()
        return {r[0]: (r[1], r[2]) for r in rows}

    def vector_search(
        self, query: str, k: int = 5
    ) -> list[dict[str, Any]]:
        """Nearest stored memories by cosine distance."""
        vector = self.embed_fn(query)
        hits = self.db.execute(
            "SELECT memory_id, distance FROM vec_memories "
            "WHERE embedding MATCH ? AND k = ? "
            "ORDER BY distance",
            (sqlite_vec.serialize_float32(vector), k),
        ).fetchall()
        if not hits:
            return []
        rows = self._rows([h[0] for h in hits])
        return [
            {
                "id": mid,
                "text": rows[mid][0],
                "created_at": rows[mid][1],
                "similarity": round(1.0 - distance, 3),
            }
            for mid, distance in hits
        ]

    def keyword_search(
        self, query: str, k: int = 5
    ) -> list[dict[str, Any]]:
        """Memories sharing literal words with the query."""
        words = re.findall(
            r"[a-z0-9][a-z0-9._-]{2,}", query.lower()
        )
        if not words:
            return []
        rows = self.db.execute(
            "SELECT id, text, created_at FROM memories"
        ).fetchall()
        scored = []
        for mid, text, created in rows:
            lower = text.lower()
            hit = sum(1 for w in words if w in lower)
            if hit:
                scored.append(
                    {
                        "id": mid,
                        "text": text,
                        "created_at": created,
                        "matched": round(hit / len(words), 3),
                    }
                )
        scored.sort(key=lambda r: -r["matched"])
        return scored[:k]

    def search(
        self, query: str, k: int = 5
    ) -> list[dict[str, Any]]:
        """Hybrid: vector + keyword + recency in one ranking."""
        now = time.time()
        merged: dict[int, dict[str, Any]] = {}
        for hit in self.vector_search(query, k * 2):
            entry = merged.setdefault(hit["id"], dict(hit))
            entry["vector"] = hit["similarity"]
        for hit in self.keyword_search(query, k * 2):
            entry = merged.setdefault(hit["id"], dict(hit))
            entry["keyword"] = hit["matched"]
        results = []
        for entry in merged.values():
            age_days = (now - entry["created_at"]) / 86400
            recency = 0.5 ** (age_days / HALF_LIFE_DAYS)
            entry["score"] = round(
                W_VECTOR * entry.get("vector", 0.0)
                + W_KEYWORD * entry.get("keyword", 0.0)
                + W_RECENCY * recency,
                3,
            )
            results.append(entry)
        results.sort(key=lambda r: -r["score"])
        return results[:k]

    def close(self) -> None:
        self.db.close()


def register_memory_tools(
    registry: ToolRegistry, store: MemoryStore
) -> None:
    """Give the agent hands for its own long-term memory."""

    def run_memory_save(text: str) -> dict[str, Any]:
        return {"saved_id": store.save(text)}

    def run_memory_search(query: str) -> dict[str, Any]:
        results = [
            {"text": r["text"], "score": r["score"]}
            for r in store.search(query)
        ]
        return {"results": results}

    registry.register(
        Tool(
            name="memory_save",
            description=(
                "Save one durable fact to long-term memory. Use "
                "it when the owner states a lasting fact, "
                "preference, or decision worth keeping."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "The fact, one sentence.",
                    }
                },
                "required": ["text"],
            },
            handler=run_memory_save,
        )
    )
    registry.register(
        Tool(
            name="memory_search",
            description=(
                "Search long-term memory. Use it before saying "
                "you do not know something about the owner or "
                "their machines."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "What to look for.",
                    }
                },
                "required": ["query"],
            },
            handler=run_memory_search,
        )
    )

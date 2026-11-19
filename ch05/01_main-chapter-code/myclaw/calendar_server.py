from __future__ import annotations

import json
import sys
from datetime import date, time
from pathlib import Path
from typing import Any

from myclaw.mcp_server import serve

DAY = {"type": "string", "description": "A date, YYYY-MM-DD"}
TOOLS = [
    {
        "name": "list_events",
        "description": "List calendar events between two dates, "
        "inclusive.",
        "inputSchema": {
            "type": "object",
            "properties": {"start": DAY, "end": DAY},
            "required": ["start", "end"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "add_event",
        "description": "Add one event to the calendar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "date": DAY,
                "time": {"type": "string", "description": "HH:MM"},
                "minutes": {"type": "integer", "description":
                            "Duration in minutes"},
            },
            "required": ["title", "date", "time"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
]


class Calendar:
    """Events kept in one JSON file, read and written on every call."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))

    def list_events(self, args: dict[str, Any]) -> str:
        start = date.fromisoformat(args["start"])
        end = date.fromisoformat(args["end"])
        events = [
            e for e in self.load()
            if start <= date.fromisoformat(e["date"]) <= end
        ]
        if not events:
            return f"No events between {start} and {end}."
        events.sort(key=lambda e: (e["date"], e["time"]))
        return "\n".join(
            f"{e['date']} {e['time']} {e['title']} ({e['minutes']} min)"
            for e in events
        )

    def add_event(self, args: dict[str, Any]) -> str:
        event = {
            "title": args["title"],
            "date": date.fromisoformat(args["date"]).isoformat(),
            "time": time.fromisoformat(args["time"]).strftime("%H:%M"),
            "minutes": int(args.get("minutes", 60)),
        }
        events = self.load() + [event]
        self.path.write_text(json.dumps(events, indent=2), "utf-8")
        return f"Added {event['title']} on {event['date']} at " \
            f"{event['time']}."


def main() -> None:
    calendar = Calendar(Path(sys.argv[1]))
    serve(
        {"name": "myclaw-calendar", "version": "0.5.0"},
        TOOLS,
        {"list_events": calendar.list_events,
         "add_event": calendar.add_event},
    )


if __name__ == "__main__":
    main()

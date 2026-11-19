from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from myclaw.gateway import parse_config
from myclaw.mcp_server import serve

TEXT = {"type": "string"}
TOOLS = [
    {
        "name": "sessions_list",
        "description": "List MyClaw's sessions with their event counts.",
        "inputSchema": {"type": "object", "additionalProperties": False},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "session_history",
        "description": "Read the messages of one MyClaw session.",
        "inputSchema": {
            "type": "object",
            "properties": {"key": TEXT},
            "required": ["key"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "message_send",
        "description": "Send a message to MyClaw's main session and "
        "return its reply.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": TEXT},
            "required": ["text"],
        },
    },
]


class GatewayClient:
    """The three REST calls the bridge makes, with the bearer token."""

    def __init__(self, config_path: Path) -> None:
        cfg = parse_config(config_path)
        self.base = f"http://{cfg.host}:{cfg.port}"
        self.headers = {"Authorization": f"Bearer {cfg.token}"}

    def get(self, path: str) -> Any:
        response = httpx.get(
            self.base + path, headers=self.headers, timeout=30.0
        )
        response.raise_for_status()
        return response.json()

    def sessions_list(self, args: dict[str, Any]) -> str:
        return json.dumps(self.get("/api/sessions"))

    def session_history(self, args: dict[str, Any]) -> str:
        key = quote(args["key"], safe=":")
        return json.dumps(self.get(f"/api/sessions/{key}/history"))

    def message_send(self, args: dict[str, Any]) -> str:
        response = httpx.post(
            self.base + "/api/message",
            headers=self.headers,
            json={"text": args["text"]},
            timeout=300.0,
        )
        response.raise_for_status()
        reply = response.json()
        if reply.get("steered"):
            return "(steered into the running turn)"
        return reply["text"] or "(no reply: the agent stayed silent)"


def main() -> None:
    client = GatewayClient(Path(sys.argv[1]))
    serve(
        {"name": "myclaw", "version": "0.5.0"},
        TOOLS,
        {
            "sessions_list": client.sessions_list,
            "session_history": client.session_history,
            "message_send": client.message_send,
        },
    )


if __name__ == "__main__":
    main()

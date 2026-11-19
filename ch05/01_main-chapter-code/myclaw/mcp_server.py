from __future__ import annotations

import json
import sys
from typing import Any, Callable

PROTOCOL = "2026-07-28"
REQUIRED = (
    "io.modelcontextprotocol/protocolVersion",
    "io.modelcontextprotocol/clientCapabilities",
)


def error(rid: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": err}


def unsupported(rid: Any, requested: Any) -> dict:
    data = {"supported": [PROTOCOL], "requested": requested}
    return error(rid, -32022, "Unsupported protocol version", data)


def check_meta(rid: Any, params: dict[str, Any]) -> dict | None:
    """An error answer if the request's _meta is missing or wrong."""
    meta = params.get("_meta")
    if not isinstance(meta, dict) or any(k not in meta for k in REQUIRED):
        return error(rid, -32602, "missing required _meta fields")
    if meta[REQUIRED[0]] != PROTOCOL:
        return unsupported(rid, meta[REQUIRED[0]])
    return None


def respond(
    message: dict[str, Any],
    info: dict[str, str],
    tools: list[dict[str, Any]],
    handlers: dict[str, Callable[[dict[str, Any]], str]],
) -> dict[str, Any]:
    """Answer one request; every answer stands on its own."""
    rid = message["id"]
    method = message.get("method")
    params = message.get("params")
    if not isinstance(params, dict):
        params = {}
    if method == "initialize":
        return unsupported(rid, params.get("protocolVersion"))
    problem = check_meta(rid, params)
    if problem:
        return problem
    if method == "server/discover":
        result = {
            "supportedVersions": [PROTOCOL],
            "capabilities": {"tools": {}},
            "ttlMs": 0,
            "cacheScope": "private",
        }
    elif method == "tools/list":
        result = {"tools": tools, "ttlMs": 0, "cacheScope": "private"}
    elif method == "tools/call":
        handler = handlers.get(params.get("name"))
        if handler is None:
            return error(rid, -32602, f"Unknown tool: {params.get('name')}")
        try:
            text, failed = handler(params.get("arguments") or {}), False
        except Exception as exc:
            text, failed = f"{type(exc).__name__}: {exc}", True
        result = {"content": [{"type": "text", "text": text}],
                  "isError": failed}
    else:
        return error(rid, -32601, f"Method not found: {method}")
    result["resultType"] = "complete"
    result["_meta"] = {"io.modelcontextprotocol/serverInfo": info}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(
    info: dict[str, str],
    tools: list[dict[str, Any]],
    handlers: dict[str, Callable[[dict[str, Any]], str]],
) -> None:
    """Read requests from stdin, write one answer per line."""
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        if not isinstance(message, dict):
            reply = error(None, -32700, "Parse error")
        elif "id" not in message:
            continue
        else:
            reply = respond(message, info, tools, handlers)
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()

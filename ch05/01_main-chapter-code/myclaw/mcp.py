from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess
from typing import Any, Callable

from myclaw import config
from myclaw.tools import Tool, ToolRegistry

PROTOCOL = "2026-07-28"
LEGACY = "2025-11-25"
MODERN_ERRORS = {-32020, -32021, -32022}
CLIENT = {"name": "myclaw", "version": "0.5.0"}
META = {
    "io.modelcontextprotocol/protocolVersion": PROTOCOL,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": CLIENT,
}
SECRET_SUFFIXES = ("_KEY", "_KEYS", "_TOKEN")


def child_env(extra: dict[str, str]) -> dict[str, str]:
    """The gateway's environment minus its keys, plus the server's own."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().endswith(SECRET_SUFFIXES)
    }
    return {**env, **extra}


class MCPError(RuntimeError):
    """A JSON-RPC error response from a server."""

    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(f"{error.get('code')} {error.get('message')}")
        self.code = error.get("code")


class MCPServer:
    """One MCP server process and the requests in flight to it."""

    probe_timeout = 10.0

    def __init__(
        self,
        name: str,
        command: str,
        args: list[str],
        log: Callable[[str], None],
        env: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.name = name
        self.command = command
        self.args = args
        self.log = log
        self.env = env or {}
        self.timeout = timeout
        self.modern = True
        self.alive = False
        self.proc: asyncio.subprocess.Process | None = None
        self.readers: list[asyncio.Task] = []
        self.pending: dict[int, asyncio.Future] = {}
        self.next_id = 0

    async def start(self) -> None:
        program = shutil.which(self.command) or self.command
        self.proc = await asyncio.create_subprocess_exec(
            program,
            *self.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=child_env(self.env),
            limit=16 * 1024 * 1024,
            start_new_session=os.name != "nt",
        )
        self.alive = True
        self.readers = [
            asyncio.create_task(self.read_stdout()),
            asyncio.create_task(self.read_stderr()),
        ]
        await self.open()

    async def read_stdout(self) -> None:
        """Match each response line to the request waiting for it."""
        try:
            async for raw in self.proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(message, dict) or "method" in message:
                    continue
                future = self.pending.pop(message.get("id"), None)
                if future is not None and not future.done():
                    future.set_result(message)
        finally:
            self.alive = False
            self.log(f"mcp {self.name}: server exited")
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("server exited"))
            self.pending.clear()

    async def read_stderr(self) -> None:
        """Copy the server's stderr (its logs) to a file of its own."""
        folder = config.home() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / f"mcp-{self.name}.log", "ab") as out:
            async for raw in self.proc.stderr:
                out.write(raw)
                out.flush()

    async def write(self, message: dict[str, Any]) -> None:
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        await self.proc.stdin.drain()

    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send one request and wait for its result."""
        if not self.alive:
            raise ConnectionError("server exited")
        self.next_id += 1
        rid = self.next_id
        params = dict(params or {})
        if self.modern:
            params["_meta"] = META
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        try:
            await self.write(
                {"jsonrpc": "2.0", "id": rid, "method": method,
                 "params": params}
            )
            reply = await asyncio.wait_for(
                future, timeout or self.timeout
            )
        finally:
            self.pending.pop(rid, None)
        if "error" in reply:
            raise MCPError(reply["error"])
        result = reply["result"]
        kind = result.get("resultType", "complete")
        if kind != "complete":
            raise RuntimeError(f"unsupported resultType {kind!r}")
        return result

    async def open(self) -> None:
        """Probe with server/discover; fall back to initialize."""
        probe = self.probe_timeout
        try:
            found = await self.request("server/discover", timeout=probe)
            self.log(
                f"mcp {self.name}: modern, "
                f"versions {found['supportedVersions']}"
            )
            return
        except MCPError as exc:
            if exc.code in MODERN_ERRORS:
                raise
            reason = str(exc)
        except asyncio.TimeoutError:
            reason = f"no answer in {probe:g} s"
        self.modern = False
        try:
            result = await self.request(
                "initialize",
                {
                    "protocolVersion": LEGACY,
                    "capabilities": {},
                    "clientInfo": CLIENT,
                },
            )
        except MCPError as exc:
            if exc.code not in MODERN_ERRORS:
                raise
            self.modern = True  # a slow modern server: ask again
            found = await self.request("server/discover")
            self.log(
                f"mcp {self.name}: modern after a slow start, "
                f"versions {found['supportedVersions']}"
            )
            return
        await self.write(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.log(
            f"mcp {self.name}: legacy ({reason}), "
            f"initialized at {result['protocolVersion']}"
        )

    async def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        while True:
            params = {} if cursor is None else {"cursor": cursor}
            result = await self.request("tools/list", params)
            tools += [
                tool for tool in result.get("tools", [])
                if isinstance(tool.get("name"), str)
                and isinstance(tool.get("inputSchema"), dict)
            ]
            cursor = result.get("nextCursor")
            if cursor is None:
                return tools

    async def call(
        self, tool: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            result = await self.request(
                "tools/call", {"name": tool, "arguments": args}
            )
        except asyncio.TimeoutError:
            return {"error": f"MCP server '{self.name}' did not answer "
                    f"in {self.timeout:.0f} s"}
        text = "\n".join(
            block.get("text", "")
            for block in result.get("content", [])
            if block.get("type") == "text"
        )
        if result.get("isError"):
            return {"error": text}
        return {"result": text}

    async def stop(self) -> None:
        if self.proc is None or self.proc.returncode is not None:
            return
        self.proc.stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
        except asyncio.TimeoutError:
            await self.kill_tree()
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.log(f"mcp {self.name}: still running after kill")
        await asyncio.wait(self.readers, timeout=1)

    async def kill_tree(self) -> None:
        """Kill the server and what it started (npx runs node under it)."""
        if os.name == "nt":
            await asyncio.to_thread(
                subprocess.run,
                ["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                capture_output=True,
            )
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGKILL)


class MCPHost:
    """Every configured server, started and stopped with the gateway."""

    def __init__(
        self, servers: dict[str, Any], log: Callable[[str], None]
    ) -> None:
        self.config = servers
        self.log = log
        self.servers: dict[str, MCPServer] = {}
        self.tools: dict[str, list[dict[str, Any]]] = {}

    async def start(self) -> None:
        for name, cfg in self.config.items():
            server = MCPServer(
                name, cfg.command, cfg.args, self.log, cfg.env
            )
            try:
                await server.start()
                self.tools[name] = await server.list_tools()
            except Exception as exc:
                reason = str(exc) or type(exc).__name__
                self.log(f"mcp {name}: not started: {reason}")
                await server.stop()
                continue
            self.servers[name] = server
            self.log(f"mcp {name}: {len(self.tools[name])} tools")

    def register(
        self, registry: ToolRegistry, loop: asyncio.AbstractEventLoop
    ) -> dict[str, str]:
        """Add every server's tools; return their permission tiers."""
        tiers = {}
        for name, server in self.servers.items():
            for tool in self.tools[name]:
                full = f"{name}__{tool['name']}"
                schema = dict(tool["inputSchema"])
                schema.pop("$schema", None)
                registry.register(
                    Tool(
                        full,
                        tool.get("description", ""),
                        schema,
                        self.handler(server, tool["name"], loop),
                    )
                )
                if self.config[name].tier:
                    tiers[full] = self.config[name].tier
        return tiers

    def handler(
        self,
        server: MCPServer,
        tool: str,
        loop: asyncio.AbstractEventLoop,
    ) -> Callable[..., dict[str, Any]]:
        """A sync handler for the worker thread that calls the server."""

        def run(**args: Any) -> dict[str, Any]:
            if not server.alive:
                return {"error": f"MCP server '{server.name}' is not "
                        "running"}
            future = asyncio.run_coroutine_threadsafe(
                server.call(tool, args), loop
            )
            return future.result(timeout=server.timeout + 5)

        return run

    async def stop(self) -> None:
        for server in self.servers.values():
            await server.stop()

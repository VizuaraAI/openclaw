from __future__ import annotations

import asyncio
import json
import secrets
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

import uvicorn
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict

from myclaw import config
from myclaw.agent import DEFAULT_POLICIES, AgentLoop, PermissionGate
from myclaw.channels import start_channels
from myclaw.mcp import MCPHost
from myclaw.memory import (
    MemoryStore,
    Workspace,
    register_memory_tools,
)
from myclaw.providers import GeminiProvider, LLMProvider
from myclaw.repl import SYSTEM_PROMPT
from myclaw.sessions import (
    SILENT_REPLY,
    Session,
    SessionStore,
    maintain,
    session_key,
)
from myclaw.tools import default_registry

STATIC_DIR = Path(__file__).parent / "static"


def _log(message: str) -> None:
    """Print with a millisecond timestamp; captures rely on it."""
    t = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(t))
    print(f"[{stamp}.{int(t * 1000) % 1000:03d}] {message}",
          flush=True)


HOT_FIELDS = {"model", "token", "telegram", "discord"}


class ChannelConfig(BaseModel):
    """Who may talk to the agent on one chat platform."""

    model_config = ConfigDict(extra="forbid")

    owners: list[int] = []
    allow_from: list[int] = []


class MCPServerConfig(BaseModel):
    """How to launch one MCP server, and its tools' tier."""

    model_config = ConfigDict(extra="forbid")

    command: str
    args: list[str] = []
    env: dict[str, str] = {}
    tier: Literal["silent", "record"] | None = None


class GatewayConfig(BaseModel):
    """The config file; unknown keys or bad types reject it whole."""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8787
    token: str
    model: str = config.DEFAULT_MODEL
    telegram: ChannelConfig | None = None
    discord: ChannelConfig | None = None
    mcp_servers: dict[str, MCPServerConfig] = {}


def parse_config(path: Path) -> GatewayConfig:
    """Read and validate the config file; raises on any problem."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return GatewayConfig.model_validate(data)


def load_config(path: Path) -> GatewayConfig:
    """Startup load: an invalid file refuses to start (exit 78)."""
    try:
        return parse_config(path)
    except (OSError, ValueError) as exc:
        print(f"[gateway] invalid config {path}: {exc}")
        raise SystemExit(78) from exc


@dataclass
class Turn:
    """One queued user turn and the future its result resolves."""

    text: str
    queued_at: float
    future: asyncio.Future
    origin: str = "web"


class SessionRuntime:
    """Everything the gateway holds for one live session."""

    def __init__(
        self, key: str, session: Session, agent: AgentLoop
    ) -> None:
        self.key = key
        self.session = session
        self.agent = agent
        self.queue: asyncio.Queue[Turn] = asyncio.Queue()
        self.watchers: set[WebSocket] = set()
        self.worker: asyncio.Task | None = None
        self.busy = False
        self.steer_times: list[float] = []

    async def broadcast(self, frame: dict[str, Any]) -> None:
        """Send one frame to every socket watching this session."""
        for ws in list(self.watchers):
            try:
                await ws.send_json(frame)
            except Exception:
                self.watchers.discard(ws)


def _event_payload(
    kind: str, data: dict[str, Any]
) -> dict[str, Any] | None:
    """Reduce an AgentLoop event to a JSON-safe tool_event body."""
    if kind == "call":
        call = data["call"]
        return {"tool": call.name, "args": call.args}
    if kind == "result":
        return {
            "tool": data["call"].name,
            "how": data["how"],
            "result": str(data["result"])[:200],
        }
    if kind == "trip":
        return {"reason": data["reason"]}
    if kind == "steer":
        return {"text": data["text"]}
    return None


def forward_events(
    runtime: SessionRuntime, loop: asyncio.AbstractEventLoop
) -> Callable[[str, dict[str, Any]], None]:
    """Bridge AgentLoop events from the worker thread, in order."""

    def on_event(kind: str, data: dict[str, Any]) -> None:
        payload = _event_payload(kind, data)
        if payload is None:
            return
        frame = {
            "type": "tool_event",
            "session": runtime.key,
            "event": kind,
            "data": payload,
        }
        asyncio.run_coroutine_threadsafe(
            runtime.broadcast(frame), loop
        )

    return on_event


class Hub:
    """Owns every live session runtime and the shared services."""

    def __init__(
        self,
        cfg: GatewayConfig,
        store: SessionStore | None = None,
        workspace: Workspace | None = None,
        provider_factory: (
            Callable[[str], LLMProvider] | None
        ) = None,
        summarizer: LLMProvider | None = None,
        memory_factory: Callable[[], MemoryStore] | None = None,
    ) -> None:
        self.cfg = cfg
        self.store = store or SessionStore()
        self.workspace = workspace or Workspace()
        self.provider_factory = provider_factory or (
            lambda model: GeminiProvider(model=model)
        )
        self.summarizer = summarizer or GeminiProvider(
            model=config.CHEAP_MODEL
        )
        self.memory_factory = memory_factory or MemoryStore
        self.runtimes: dict[str, SessionRuntime] = {}
        self.mcp = MCPHost(cfg.mcp_servers, _log)

    def runtime(self, key: str) -> SessionRuntime:
        """The live runtime for a session key, built on first use."""
        existing = self.runtimes.get(key)
        if existing:
            return existing
        session = Session(self.store, self.store.resolve(key))
        registry = default_registry()
        register_memory_tools(
            registry, self.memory_factory()
        )
        tiers = self.mcp.register(registry, asyncio.get_running_loop())
        agent = AgentLoop(
            provider=self.provider_factory(self.cfg.model),
            registry=registry,
            gate=PermissionGate(policies={**DEFAULT_POLICIES, **tiers}),
            system_prompt=self.workspace.system_prompt(
                SYSTEM_PROMPT
            ),
            session=session,
        )
        runtime = SessionRuntime(key, session, agent)
        agent.on_event = forward_events(
            runtime, asyncio.get_running_loop()
        )
        runtime.worker = asyncio.create_task(self._work(runtime))
        self.runtimes[key] = runtime
        return runtime

    def submit(
        self, runtime: SessionRuntime, text: str, origin: str = "web"
    ) -> Turn | None:
        """Queue one message, or steer it and return None."""
        if runtime.busy:
            runtime.agent.post(text)
            runtime.steer_times.append(time.time())
            _log(f"steer  -> {runtime.key}: {text[:48]!r}")
            return None
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        turn = Turn(text, time.time(), future, origin)
        runtime.queue.put_nowait(turn)
        _log(f"queued -> {runtime.key}: {text[:48]!r}")
        return turn

    async def _work(self, runtime: SessionRuntime) -> None:
        """One turn at a time; late steers become followups."""
        while True:
            turn = await runtime.queue.get()
            runtime.busy = True
            try:
                result = await self._run_turn(runtime, turn)
                if not turn.future.done():
                    turn.future.set_result(result)
                while not runtime.agent.steer.empty():
                    text = runtime.agent.steer.get()
                    arrived = (
                        runtime.steer_times.pop(0)
                        if runtime.steer_times
                        else time.time()
                    )
                    loop = asyncio.get_running_loop()
                    follow = Turn(
                        text, arrived, loop.create_future(),
                        turn.origin,
                    )
                    _log(
                        f"follow -> {runtime.key}: "
                        f"{text[:48]!r}"
                    )
                    await self._run_turn(runtime, follow)
                runtime.steer_times.clear()
            except asyncio.CancelledError:
                if not turn.future.done():
                    turn.future.set_result(
                        {"session": runtime.key, "reset": True}
                    )
                raise
            except Exception as exc:
                if not turn.future.done():
                    turn.future.set_exception(exc)
                await runtime.broadcast({
                    "type": "error", "error": str(exc),
                    "origin": turn.origin,
                })
            finally:
                runtime.busy = False

    async def _run_turn(
        self, runtime: SessionRuntime, turn: Turn
    ) -> dict[str, Any]:
        """Run one turn in a thread; deliver and return the result."""
        provider = runtime.agent.provider
        provider.model = self.cfg.model
        started = time.time()
        waited = int((started - turn.queued_at) * 1000)
        _log(f"start  -> {runtime.key} (waited {waited} ms)")
        stats = await asyncio.to_thread(
            runtime.agent.run, turn.text
        )
        reply = runtime.agent.last_reply
        silent = reply.strip() == SILENT_REPLY
        notes = await asyncio.to_thread(
            maintain,
            runtime.agent,
            runtime.session,
            self.summarizer,
            self.workspace.root,
        )
        result: dict[str, Any] = {
            "session": runtime.key,
            "text": None if silent else reply,
            "silent": silent,
            "model": provider.model,
            "usage": {
                "prompt": stats.usage.prompt,
                "output": stats.usage.output,
                "total": stats.usage.total,
            },
            "queued_ms": waited,
            "turn_s": round(time.time() - started, 2),
            "origin": turn.origin,
        }
        if notes:
            result["maintenance"] = notes
        _log(
            f"finish -> {runtime.key} ({result['turn_s']}s, "
            f"{result['usage']['total']} tokens)"
        )
        if not silent:
            await runtime.broadcast(
                {"type": "response", **result}
            )
        return result

    def drop(self, key: str) -> str:
        """Archive the session and forget its runtime; returns the
        fresh session id the key now points at."""
        runtime = self.runtimes.pop(key, None)
        if runtime and runtime.worker:
            runtime.worker.cancel()
            while not runtime.queue.empty():
                turn = runtime.queue.get_nowait()
                turn.future.set_result(
                    {"session": key, "reset": True}
                )
        return self.store.reset(key)


class MessageIn(BaseModel):
    """Body of POST /api/message."""

    text: str
    peer: str = "owner"
    scope: str = "main"


async def watch_config(
    hub: Hub, path: Path, interval: float = 1.0
) -> None:
    """Poll the file's mtime; validate and apply on change."""
    try:
        last = path.stat().st_mtime
    except OSError:
        last = 0.0
    while True:
        await asyncio.sleep(interval)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime == last:
            continue
        last = mtime
        try:
            fresh = parse_config(path)
        except (OSError, ValueError) as exc:
            _log(f"config NOT applied, file invalid: {exc}")
            continue
        old, hub.cfg = hub.cfg, fresh
        changed = [
            name
            for name in GatewayConfig.model_fields
            if getattr(fresh, name) != getattr(old, name)
        ]
        hot = [f for f in changed if f in HOT_FIELDS]
        cold = [f for f in changed if f not in HOT_FIELDS]
        if hot:
            _log(f"config reloaded, applied live: {hot}")
        if cold:
            _log(f"config changed, restart required: {cold}")


def create_app(
    config_path: Path | str = "config.json",
    hub: Hub | None = None,
) -> FastAPI:
    """Build the FastAPI app around a Hub."""
    path = Path(config_path)
    hub = hub or Hub(load_config(path))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher = asyncio.create_task(watch_config(hub, path))
        await hub.mcp.start()
        channels = await start_channels(hub, _log)
        _log(
            f"gateway up on {hub.cfg.host}:{hub.cfg.port} "
            f"(model {hub.cfg.model})"
        )
        yield
        for channel in channels:
            await channel.stop()
        await hub.mcp.stop()
        watcher.cancel()

    app = FastAPI(lifespan=lifespan)
    app.state.hub = hub

    def _token_ok(supplied: str) -> bool:
        return secrets.compare_digest(supplied, hub.cfg.token)

    async def require_token(request: Request) -> None:
        header = request.headers.get("authorization", "")
        if not secrets.compare_digest(
            header, f"Bearer {hub.cfg.token}"
        ):
            raise HTTPException(
                status_code=401,
                detail="missing or invalid bearer token",
            )

    guarded = [Depends(require_token)]

    @app.websocket("/ws")
    async def websocket_chat(ws: WebSocket) -> None:
        await ws.accept()
        try:
            first = await ws.receive_json()
        except (WebSocketDisconnect, ValueError):
            return
        if first.get("type") != "connect" or not _token_ok(
            str(first.get("token", ""))
        ):
            await ws.send_json(
                {
                    "type": "error",
                    "error": "first frame must be connect "
                    "with a valid token",
                }
            )
            await ws.close(code=1008)
            return
        key = session_key(
            channel="web",
            peer=str(first.get("peer", "owner")),
            scope=str(first.get("scope", "main")),
        )
        runtime = hub.runtime(key)
        runtime.watchers.add(ws)
        await ws.send_json(
            {
                "type": "connect",
                "ok": True,
                "session": key,
                "session_id": runtime.session.id,
                "messages": len(runtime.session.messages),
                "model": hub.cfg.model,
            }
        )
        try:
            while True:
                frame = await ws.receive_json()
                if frame.get("type") != "message" or not frame.get(
                    "text"
                ):
                    await ws.send_json(
                        {
                            "type": "error",
                            "error": "expected a message frame "
                            "with text",
                        }
                    )
                    continue
                text = str(frame["text"])
                hub.submit(runtime, text)
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            runtime.watchers.discard(ws)

    @app.post("/api/message", dependencies=guarded)
    async def post_message(body: MessageIn) -> dict[str, Any]:
        key = session_key("web", body.peer, body.scope)
        runtime = hub.runtime(key)
        turn = hub.submit(runtime, body.text)
        if turn is None:
            return {"session": key, "steered": True}
        return await turn.future

    @app.get("/api/sessions", dependencies=guarded)
    async def list_sessions() -> list[dict[str, Any]]:
        out = []
        for key, sid in hub.store.mapping().items():
            out.append(
                {
                    "key": key,
                    "id": sid,
                    "events": len(hub.store.read(sid)),
                    "live": key in hub.runtimes,
                }
            )
        return out

    @app.get(
        "/api/sessions/{key:path}/history", dependencies=guarded
    )
    async def get_history(key: str) -> list[dict[str, Any]]:
        sid = hub.store.mapping().get(key)
        if sid is None:
            raise HTTPException(
                status_code=404, detail=f"no session for {key}"
            )
        out = []
        for event in hub.store.read(sid):
            if event.get("type") != "message":
                continue
            m = event["message"]
            if m["role"] == "tool":
                out.append({"role": "tool", "tool": m["name"]})
            elif m.get("tool_calls"):
                out.append(
                    {
                        "role": "assistant",
                        "calls": [
                            c["name"] for c in m["tool_calls"]
                        ],
                    }
                )
            else:
                out.append(
                    {"role": m["role"], "content": m["content"]}
                )
        return out

    @app.delete("/api/sessions/{key:path}", dependencies=guarded)
    async def delete_session(key: str) -> dict[str, str]:
        if key not in hub.store.mapping():
            raise HTTPException(
                status_code=404, detail=f"no session for {key}"
            )
        new_id = hub.drop(key)
        return {"key": key, "new_id": new_id}

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/readyz")
    async def readyz() -> Any:
        problems = []
        try:
            config.load_gemini_keys()
        except RuntimeError as exc:
            problems.append(str(exc))
        if not hub.store.root.exists():
            problems.append("sessions directory missing")
        if problems:
            return JSONResponse(
                {"ok": False, "problems": problems},
                status_code=503,
            )
        return {
            "ok": True,
            "sessions": len(hub.store.mapping()),
        }

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "chat.html")

    return app


def main(argv: list[str] | None = None) -> None:
    """Entry point: python -m myclaw.gateway [config.json]"""
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else Path("config.json")
    if not path.exists():
        starter = GatewayConfig(token=secrets.token_hex(16))
        path.write_text(
            starter.model_dump_json(indent=2), encoding="utf-8"
        )
        print(f"[gateway] wrote starter config to {path}")
        print(f"[gateway] your token: {starter.token}")
    app = create_app(path)
    cfg = app.state.hub.cfg
    uvicorn.run(
        app, host=cfg.host, port=cfg.port, log_level="warning"
    )


if __name__ == "__main__":
    main()

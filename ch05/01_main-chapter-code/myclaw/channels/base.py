from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable

from myclaw.media import EXTENSIONS, save_media, transcribe
from myclaw.sessions import session_key


@dataclass
class Media:
    """One attachment, still on the platform's servers."""

    kind: str
    mime: str
    ref: str


@dataclass
class NormalizedMessage:
    """One inbound chat message, the same shape on every platform."""

    channel: str
    sender: str
    chat: str
    text: str
    is_dm: bool
    media: list[Media] = field(default_factory=list)


def split_text(text: str, limit: int) -> list[str]:
    """Cut text into pieces of at most limit characters."""
    pieces = []
    while len(text) > limit:
        for sep in ("\n\n", "\n", " "):
            cut = text.rfind(sep, 0, limit)
            if cut > 0:
                break
        else:
            cut, sep = limit, ""
        pieces.append(text[:cut])
        text = text[cut + len(sep):]
    pieces.append(text)
    return [piece for piece in pieces if piece.strip()]


class ChannelWatcher:
    """Watches a session for the frames that belong to one chat."""

    def __init__(
        self, adapter: ChannelAdapter, chat: str, origin: str
    ) -> None:
        self.adapter = adapter
        self.chat = chat
        self.origin = origin

    async def send_json(self, frame: dict[str, Any]) -> None:
        if frame.get("origin") != self.origin:
            return
        if frame.get("type") == "response":
            text = frame["text"]
        elif frame.get("type") == "error":
            text = f"MyClaw hit an error: {frame['error']}"
        else:
            return
        try:
            await self.adapter.send_text(self.chat, text, frame)
        except Exception as exc:
            self.adapter.log(f"{self.adapter.name}: send failed: {exc}")


class ChannelAdapter:
    """What every platform adapter shares; subclasses add I/O."""

    name = "channel"

    def __init__(self, hub: Any, log: Callable[[str], None]) -> None:
        self.hub = hub
        self.log = log
        self.watchers: dict[str, ChannelWatcher] = {}
        self.typing: dict[str, asyncio.Task] = {}

    def allowed(self, sender: str) -> bool:
        cfg = getattr(self.hub.cfg, self.name)
        if cfg is None:
            return False
        return int(sender) in cfg.owners + cfg.allow_from

    def session_for(self, msg: NormalizedMessage) -> str:
        cfg = getattr(self.hub.cfg, self.name)
        if msg.is_dm and int(msg.sender) in cfg.owners:
            return session_key(scope="main")
        if msg.is_dm:
            return session_key(self.name, msg.sender, "per-peer")
        return session_key(
            f"{self.name}:{msg.chat}", msg.sender, "per-channel-peer"
        )

    async def handle(self, msg: NormalizedMessage) -> None:
        if not self.allowed(msg.sender):
            self.log(f"{self.name}: ignored {msg.sender} (not allowed)")
            return
        key = self.session_for(msg)
        if msg.media:
            await self.typing_once(msg.chat)
        try:
            text = await self.prepare(msg)
        except Exception as exc:
            self.log(f"{self.name}: attachment failed: {exc}")
            note = f"MyClaw could not read that attachment: {exc}"
            await self.send_text(msg.chat, note, {})
            return
        if not text:
            return
        origin = f"{self.name}:{msg.chat}"
        watcher = self.watchers.setdefault(
            origin, ChannelWatcher(self, msg.chat, origin)
        )
        runtime = self.hub.runtime(key)
        runtime.watchers.add(watcher)
        self.log(f"{self.name}: {msg.sender} -> {key}: {text[:48]!r}")
        self.hub.submit(runtime, text, origin=origin)
        task = self.typing.get(msg.chat)
        if task is None or task.done():
            self.typing[msg.chat] = asyncio.create_task(
                self.keep_typing(msg.chat, runtime)
            )

    async def prepare(self, msg: NormalizedMessage) -> str:
        """The text the agent receives, with media turned into text."""
        parts = [msg.text] if msg.text else []
        for item in msg.media:
            if item.mime not in EXTENSIONS:
                parts.append(f"[unsupported attachment: {item.mime}]")
                continue
            data = await self.fetch_media(item)
            rel = save_media(data, item.mime)
            if item.kind == "photo":
                parts.append(f"[image: {rel}]")
                continue
            text, usage, seconds = await asyncio.to_thread(
                transcribe, rel, self.hub.cfg.model
            )
            self.log(
                f"{self.name}: transcribed {rel} "
                f"({usage.total} tokens, {seconds}s)"
            )
            parts.append(f"[voice note transcript] {text}")
        return "\n".join(parts)

    async def typing_once(self, chat: str) -> None:
        try:
            await self.send_typing(chat)
        except Exception as exc:
            self.log(f"{self.name}: typing failed: {exc}")

    async def keep_typing(self, chat: str, runtime: Any) -> None:
        """Refresh the typing status while the session has work."""
        while runtime.busy or not runtime.queue.empty():
            await self.typing_once(chat)
            await asyncio.sleep(4)

    async def start(self) -> None:
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    async def send_text(
        self, chat: str, text: str, frame: dict[str, Any]
    ) -> None:
        raise NotImplementedError

    async def send_typing(self, chat: str) -> None:
        raise NotImplementedError

    async def fetch_media(self, item: Media) -> bytes:
        raise NotImplementedError

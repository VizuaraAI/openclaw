from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

import httpx

from myclaw.channels.base import (
    ChannelAdapter,
    Media,
    NormalizedMessage,
    split_text,
)

logging.getLogger("httpx").setLevel(logging.WARNING)

API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    """A failed Bot API call, with the token already removed."""


class TelegramAdapter(ChannelAdapter):
    name = "telegram"
    limit = 4000

    def __init__(
        self,
        hub: Any,
        token: str,
        log: Callable[[str], None],
        api: str = API,
    ) -> None:
        self.token = token
        super().__init__(hub, lambda line: log(self.redact(line)))
        self.api = api
        self.client = httpx.AsyncClient(timeout=40.0)
        self.task: asyncio.Task | None = None

    def redact(self, text: str) -> str:
        return text.replace(self.token, "<TOKEN>")

    async def call(self, method: str, **params: Any) -> Any:
        """One Bot API request; returns its result or raises."""
        url = f"{self.api}/bot{self.token}/{method}"
        body = {k: v for k, v in params.items() if v is not None}
        try:
            response = await self.client.post(url, json=body)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TelegramError(
                self.redact(f"{method}: {type(exc).__name__}: {exc}")
            ) from None
        if not data.get("ok"):
            raise TelegramError(
                f"{method}: {data.get('error_code')} "
                f"{self.redact(str(data.get('description')))}"
            )
        return data["result"]

    async def start(self) -> None:
        self.task = asyncio.create_task(self.poll())

    async def stop(self) -> None:
        tasks = [t for t in [self.task, *self.typing.values()] if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.client.aclose()

    async def poll(self) -> None:
        """Long-poll getUpdates forever, one update at a time."""
        offset = None
        first = True
        while True:
            try:
                if first:
                    await self.call("deleteWebhook")
                updates = await self.call(
                    "getUpdates",
                    offset=offset,
                    timeout=0 if first else 30,
                    allowed_updates=["message"],
                )
            except Exception as exc:
                self.log(f"telegram: {exc}")
                await asyncio.sleep(5)
                continue
            if first:
                self.log(f"telegram: polling, {len(updates)} waiting")
                first = False
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    msg = self.normalize(update)
                    if msg is not None:
                        await self.handle(msg)
                except Exception as exc:
                    self.log(f"telegram: failed: {exc}")

    def normalize(self, update: dict[str, Any]) -> NormalizedMessage | None:
        message = update.get("message")
        if not message or message["chat"]["type"] != "private":
            return None
        media = []
        for kind in ("voice", "audio"):
            if kind in message:
                item = message[kind]
                mime = item.get("mime_type", "audio/ogg")
                media.append(Media(kind, mime, item["file_id"]))
        if "photo" in message:
            largest = max(message["photo"], key=lambda size: size["width"])
            media.append(Media("photo", "image/jpeg", largest["file_id"]))
        return NormalizedMessage(
            channel="telegram",
            sender=str(message["from"]["id"]),
            chat=str(message["chat"]["id"]),
            text=message.get("text") or message.get("caption") or "",
            is_dm=True,
            media=media,
        )

    async def send_text(
        self, chat: str, text: str, frame: dict[str, Any]
    ) -> None:
        for piece in split_text(text, self.limit):
            await self.call("sendMessage", chat_id=int(chat), text=piece)

    async def send_typing(self, chat: str) -> None:
        await self.call(
            "sendChatAction", chat_id=int(chat), action="typing"
        )

    async def fetch_media(self, item: Media) -> bytes:
        info = await self.call("getFile", file_id=item.ref)
        url = f"{self.api}/file/bot{self.token}/{info['file_path']}"
        try:
            response = await self.client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise TelegramError(self.redact(f"download: {exc}")) from None
        return response.content

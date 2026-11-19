from __future__ import annotations

import asyncio
from typing import Any, Callable

import discord
import httpx

from myclaw.channels.base import (
    ChannelAdapter,
    Media,
    NormalizedMessage,
    split_text,
)


class DiscordAdapter(ChannelAdapter):
    name = "discord"
    limit = 2000

    def __init__(
        self, hub: Any, token: str, log: Callable[[str], None]
    ) -> None:
        super().__init__(hub, log)
        self.token = token
        intents = discord.Intents.default()
        intents.message_content = True
        self.client = discord.Client(intents=intents)
        self.client.event(self.on_ready)
        self.client.event(self.on_message)
        self.channels: dict[str, Any] = {}
        self.task: asyncio.Task | None = None

    async def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        """client.run() would own the event loop; start() shares ours."""
        try:
            await self.client.start(self.token)
        except Exception as exc:
            self.log(f"discord: stopped: {type(exc).__name__}: {exc}")

    async def on_ready(self) -> None:
        self.log(f"discord: connected as {self.client.user}")

    async def stop(self) -> None:
        await self.client.close()
        tasks = [t for t in [self.task, *self.typing.values()] if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.log("discord: stopped")

    async def on_message(self, message: Any) -> None:
        if message.author.bot:
            return
        self.channels[str(message.channel.id)] = message.channel
        media = []
        for item in message.attachments:
            mime = (item.content_type or "").split(";")[0]
            kind = "photo" if mime.startswith("image/") else "voice"
            media.append(Media(kind, mime, item.url))
        msg = NormalizedMessage(
            channel="discord",
            sender=str(message.author.id),
            chat=str(message.channel.id),
            text=message.content,
            is_dm=message.guild is None,
            media=media,
        )
        try:
            await self.handle(msg)
        except Exception as exc:
            self.log(f"discord: failed: {exc}")

    async def send_text(
        self, chat: str, text: str, frame: dict[str, Any]
    ) -> None:
        channel = self.channels[chat]
        pieces = split_text(text, self.limit)
        for number, piece in enumerate(pieces, start=1):
            embed = None
            if number == len(pieces) and "usage" in frame:
                embed = discord.Embed()
                embed.set_footer(
                    text=f"{frame['model']} · "
                    f"{frame['usage']['total']} tokens · "
                    f"{frame['turn_s']}s"
                )
            await channel.send(piece, embed=embed)

    async def send_typing(self, chat: str) -> None:
        await self.channels[chat].typing()

    async def fetch_media(self, item: Media) -> bytes:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.get(item.ref)
            response.raise_for_status()
            return response.content

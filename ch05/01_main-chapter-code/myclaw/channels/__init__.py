from __future__ import annotations

import contextlib
import os
from typing import Any, Callable

from myclaw.channels.base import ChannelAdapter
from myclaw.channels.discord_adapter import DiscordAdapter
from myclaw.channels.telegram import TelegramAdapter


async def start_channels(
    hub: Any, log: Callable[[str], None]
) -> list[ChannelAdapter]:
    """Start every channel that has a config section and a token."""
    adapters: list[ChannelAdapter] = []
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if hub.cfg.telegram is not None and token:
        adapters.append(TelegramAdapter(hub, token, log))
    token = os.environ.get("DISCORD_BOT_TOKEN")
    if hub.cfg.discord is not None and token:
        adapters.append(DiscordAdapter(hub, token, log))
    started: list[ChannelAdapter] = []
    for adapter in adapters:
        try:
            await adapter.start()
        except Exception as exc:
            adapter.log(f"{adapter.name}: not started: {exc}")
            with contextlib.suppress(Exception):
                await adapter.stop()
            continue
        adapter.log(f"{adapter.name}: started")
        started.append(adapter)
    return started

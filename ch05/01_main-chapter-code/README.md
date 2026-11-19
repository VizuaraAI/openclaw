# Chapter 5 code: channels and MCP

This folder holds MyClaw as it stands at the end of chapter 5: the gateway from chapter 4, now reachable from Telegram and Discord, with voice notes and photos sent to Gemini, an MCP host that adds the tools of MCP servers, a small calendar server, and a bridge that offers MyClaw's sessions to other MCP hosts.

## Install

Create a virtual environment in this folder and install the requirements:

```bash
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # on Windows: copy .env.example .env
```

Then put your Gemini API key in `.env` as `GEMINI_API_KEY`, and the bot
tokens as `TELEGRAM_BOT_TOKEN` and `DISCORD_BOT_TOKEN`. The code needs
Python 3.12 or later.

On macOS, create the virtual environment with Python from Homebrew. The
Python from python.org cannot load SQLite extensions, and the memory store
in `myclaw/memory.py` needs one, sqlite-vec:

```bash
brew install python@3.12
$(brew --prefix python@3.12)/bin/python3.12 -m venv .venv
```

The reference MCP servers run with `uvx` (from uv) and `npx` (from
Node.js). Install both if you want to connect the time and filesystem
servers.

## Configure

Add the channel and MCP sections to `config.json`. The numbers are your own
numeric user IDs; each channel answers only the IDs listed in it:

```json
{
  "host": "127.0.0.1",
  "port": 8787,
  "token": "your-gateway-token",
  "telegram": {"owners": [123456789], "allow_from": []},
  "discord": {"owners": [123456789012345678], "allow_from": []},
  "mcp_servers": {
    "time": {
      "command": "uvx",
      "args": ["mcp-server-time==2026.10.28"],
      "tier": "record"
    },
    "calendar": {
      "command": "python",
      "args": ["-m", "myclaw.calendar_server", "events.json"],
      "tier": "record"
    }
  }
}
```

Start the gateway from this folder so that `python -m
myclaw.calendar_server` finds the `myclaw` package. From another folder,
add `"env": {"PYTHONPATH": "/path/to/this/folder"}` to the calendar entry.
A server without a `tier` is listed, but the gateway denies its tools.

## Run

Start the gateway:

```bash
python -m myclaw.gateway config.json
```

Then send your bot a message in Telegram or Discord. The gateway log shows
each channel starting, each MCP server with its number of tools, and each
message with the session it went to.

To offer MyClaw's sessions to another MCP host, configure that host to
start this command while the gateway runs:

```bash
python -m myclaw.mcp_serve config.json
```

## Tests

```bash
pytest
```

The tests cover this chapter and every earlier one. They use stub
providers, a fake Telegram server on localhost, and small MCP servers
written into a temporary folder, so they need no API key, no bot token,
and no network.

## Files

| Path | What it holds |
|---|---|
| `myclaw/config.py` | the model IDs and the API key loader |
| `myclaw/providers.py` | the provider types, `GeminiProvider` with key rotation and media markers, the OpenAI-compatible and Ollama providers, and `FailoverProvider` |
| `myclaw/tools.py` | argument validation, the tool registry, and the five tools |
| `myclaw/agent.py` | the ReAct loop, the permission gate, and the circuit breaker |
| `myclaw/repl.py` | the terminal REPL |
| `myclaw/__main__.py` | the entry point for `python -m myclaw` |
| `myclaw/sessions.py` | session files, session keys, the token meter, compaction, and the memory flush |
| `myclaw/memory.py` | the workspace files, embeddings, and the memory store with hybrid search |
| `myclaw/gateway.py` | the gateway, now with the channel and MCP config sections and the origin of each turn |
| `myclaw/channels/base.py` | the message shape, `split_text`, the channel watcher, and the adapter base class |
| `myclaw/channels/telegram.py` | the Telegram adapter, written on the Bot API with httpx |
| `myclaw/channels/discord_adapter.py` | the Discord adapter, on discord.py |
| `myclaw/channels/__init__.py` | `start_channels` |
| `myclaw/media.py` | saving media files and transcribing voice notes |
| `myclaw/mcp.py` | the MCP host: one `MCPServer` per server process, and `MCPHost` |
| `myclaw/mcp_server.py` | a small stdio MCP server loop |
| `myclaw/calendar_server.py` | the calendar MCP server |
| `myclaw/mcp_serve.py` | MyClaw's own MCP server, the bridge to the gateway |
| `myclaw/static/chat.html` | the WebChat page |
| `tests/` | the offline tests |

## Listings

Where each listing of the chapter lives in this folder.

| Listing | File | Code |
|---|---|---|
| 5.1 | `myclaw/channels/base.py` | imports (without the media import that listing 5.21 adds), `Media`, `NormalizedMessage` |
| 5.2 | `myclaw/gateway.py` | `Turn`, `Hub.submit` |
| 5.3 | `myclaw/gateway.py` | `Hub._work` |
| 5.4 | `myclaw/gateway.py` | `Hub._run_turn` |
| 5.5 | `myclaw/gateway.py` | `HOT_FIELDS`, `ChannelConfig`, `GatewayConfig` |
| 5.6 | `myclaw/channels/base.py` | `split_text` |
| 5.7 | `myclaw/channels/base.py` | `ChannelWatcher` |
| 5.8 | `myclaw/channels/base.py` | `ChannelAdapter`, `allowed`, `session_for` |
| 5.9 | `myclaw/channels/base.py` | `ChannelAdapter.handle` (text-only form; the full form is listing 5.21) |
| 5.10 | `myclaw/channels/base.py` | `prepare` (text-only form; the full form is listing 5.22), `typing_once`, `keep_typing`, the subclass methods |
| 5.11 | `myclaw/channels/telegram.py` | imports, `TelegramError`, `TelegramAdapter.__init__`, `redact` |
| 5.12 | `myclaw/channels/telegram.py` | `call` |
| 5.13 | `myclaw/channels/telegram.py` | `start`, `stop`, `poll` |
| 5.14 | `myclaw/channels/telegram.py` | `normalize` |
| 5.15 | `myclaw/channels/telegram.py` | `send_text`, `send_typing` |
| 5.16 | `myclaw/channels/__init__.py` | `start_channels` (Telegram only; the full file is listing 5.27) |
| 5.17 | `myclaw/gateway.py` | `lifespan` (in `create_app`, without the MCP lines that listing 5.40 adds) |
| 5.18 | `myclaw/providers.py` | imports, `MEDIA_MARKER`, `MIME_TYPES`, `media_parts` |
| 5.19 | `myclaw/providers.py` | `GeminiProvider._to_contents` |
| 5.20 | `myclaw/media.py` | `save_media`, `transcribe` |
| 5.21 | `myclaw/channels/base.py` | `ChannelAdapter.handle` |
| 5.22 | `myclaw/channels/base.py` | `ChannelAdapter.prepare` |
| 5.23 | `myclaw/channels/telegram.py` | `fetch_media` |
| 5.24 | `myclaw/channels/discord_adapter.py` | imports, `DiscordAdapter.__init__`, `start`, `run`, `on_ready` |
| 5.25 | `myclaw/channels/discord_adapter.py` | `stop`, `on_message` |
| 5.26 | `myclaw/channels/discord_adapter.py` | `send_text`, `send_typing`, `fetch_media` |
| 5.27 | `myclaw/channels/__init__.py` | the whole file |
| 5.28 | `myclaw/mcp.py` | imports, constants, `child_env`, `MCPError` |
| 5.29 | `myclaw/mcp.py` | `MCPServer.__init__`, `start` |
| 5.30 | `myclaw/mcp.py` | `read_stdout`, `read_stderr` |
| 5.31 | `myclaw/mcp.py` | `write`, `request` |
| 5.32 | `myclaw/mcp.py` | `open` |
| 5.33 | `myclaw/mcp.py` | `list_tools`, `call` |
| 5.34 | `myclaw/mcp.py` | `stop`, `kill_tree` |
| 5.35 | `myclaw/mcp.py` | `MCPHost.__init__`, `start` |
| 5.36 | `myclaw/mcp.py` | `register`, `handler`, `stop` (without the `$schema` line; listing 5.41 adds it) |
| 5.37 | `myclaw/gateway.py` | imports, `MCPServerConfig`, `GatewayConfig.mcp_servers` |
| 5.38 | `myclaw/gateway.py` | `Hub.__init__` |
| 5.39 | `myclaw/gateway.py` | `Hub.runtime` |
| 5.40 | `myclaw/gateway.py` | `lifespan` (in `create_app`) |
| 5.41 | `myclaw/mcp.py` | `MCPHost.register` |
| 5.42 | `myclaw/mcp_server.py` | constants, `error`, `unsupported`, `check_meta` |
| 5.43 | `myclaw/mcp_server.py` | `respond` |
| 5.44 | `myclaw/mcp_server.py` | `serve` |
| 5.45 | `myclaw/calendar_server.py` | the tool schemas |
| 5.46 | `myclaw/calendar_server.py` | `Calendar` |
| 5.47 | `myclaw/calendar_server.py` | `main` |
| 5.48 | `myclaw/mcp_serve.py` | imports, the tool schemas |
| 5.49 | `myclaw/mcp_serve.py` | `GatewayClient` |
| 5.50 | `myclaw/mcp_serve.py` | `main` |

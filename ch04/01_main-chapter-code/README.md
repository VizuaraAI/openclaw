# Chapter 4 code: the gateway

This folder holds MyClaw as it stands at the end of chapter 4: the agent from chapters 2 and 3, now owned by one FastAPI server process, the gateway. Clients reach it over a typed WebSocket protocol and a small REST API behind a bearer token, and the gateway serves the WebChat page at its root.

## Install

Create a virtual environment in this folder and install the requirements:

```bash
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # on Windows: copy .env.example .env
```

Then put your Gemini API key in `.env` as `GEMINI_API_KEY`. The code needs
Python 3.12 or later.

On macOS, create the virtual environment with Python from Homebrew. The
Python from python.org cannot load SQLite extensions, and the memory store
in `myclaw/memory.py` needs one, sqlite-vec:

```bash
brew install python@3.12
$(brew --prefix python@3.12)/bin/python3.12 -m venv .venv
```

## Run

Start the gateway:

```bash
python -m myclaw.gateway config.json
```

If `config.json` does not exist yet, the gateway writes a starter config
with a random token and prints the token once.

The probes answer without the token, and the REST endpoints refuse a
request without it:

```bash
curl -s http://127.0.0.1:8787/healthz
curl -s http://127.0.0.1:8787/readyz
curl -si http://127.0.0.1:8787/api/sessions
curl -s -H "Authorization: Bearer tok-web-demo-4f2a" \
    http://127.0.0.1:8787/api/sessions
```

Replace `tok-web-demo-4f2a` with the token your gateway printed.

For the milestone, open `http://127.0.0.1:8787/` in a browser and paste the
token. Then, in a second terminal, run the terminal client:

```bash
python worked_examples/ch04/ws_client.py --token YOUR_TOKEN \
    --send "hello there"
```

A config file with a mistyped key refuses to start with exit code 78:

```bash
python -m myclaw.gateway bad.json
```

## Tests

```bash
pytest
```

The tests cover this chapter and every earlier one. They use stub
providers, so they need no API key and no network.

## Files

| Path | What it holds |
|---|---|
| `myclaw/config.py` | the model IDs and the API key loader |
| `myclaw/providers.py` | the provider types, `GeminiProvider` with key rotation, the OpenAI-compatible and Ollama providers, and `FailoverProvider` |
| `myclaw/tools.py` | argument validation, the tool registry, and the five tools |
| `myclaw/agent.py` | the ReAct loop, the permission gate, and the circuit breaker |
| `myclaw/repl.py` | the terminal REPL |
| `myclaw/__main__.py` | the entry point for `python -m myclaw` |
| `myclaw/sessions.py` | session files, session keys, the token meter, compaction, and the memory flush |
| `myclaw/memory.py` | the workspace files, embeddings, and the memory store with hybrid search |
| `myclaw/gateway.py` | the gateway: config validation, the HTTP and WebSocket surfaces, the hub, and the config watcher |
| `myclaw/static/chat.html` | the WebChat page |
| `tests/` | the offline tests |
| `worked_examples/ch04/` | the terminal client `ws_client.py`, the connect-frame script, and the captures the chapter refers to |

## Listings

Where each listing of the chapter lives in this folder.

| Listing | File | Code |
|---|---|---|
| 4.1 | `myclaw/gateway.py` | imports |
| 4.2 | `myclaw/gateway.py` | `STATIC_DIR`, `_log`, `GatewayConfig`, `parse_config`, `load_config` |
| 4.3 | `myclaw/gateway.py` | `create_app` (with `lifespan`, `_token_ok`, `require_token`) |
| 4.4 | `myclaw/gateway.py` | `healthz`, `readyz`, `index` (in `create_app`), `main` |
| 4.5 | `myclaw/sessions.py` | `SessionStore.mapping` |
| 4.6 | `myclaw/gateway.py` | `websocket_chat` (in `create_app`) |
| 4.7 | `myclaw/gateway.py` | `websocket_chat` (in `create_app`) |
| 4.8 | `myclaw/gateway.py` | `SessionRuntime` |
| 4.9 | `myclaw/gateway.py` | `Hub` |
| 4.10 | `myclaw/gateway.py` | `Hub.runtime` |
| 4.11 | `myclaw/memory.py` | `MemoryStore.__init__` |
| 4.12 | `myclaw/gateway.py` | `_event_payload` |
| 4.13 | `myclaw/gateway.py` | `forward_events` (with `on_event`) |
| 4.14 | `myclaw/gateway.py` | `Turn` |
| 4.15 | `myclaw/gateway.py` | `Hub.submit` |
| 4.16 | `myclaw/gateway.py` | `Hub._run_turn` |
| 4.17 | `myclaw/gateway.py` | `Hub._run_turn` |
| 4.18 | `myclaw/gateway.py` | `Hub._work` |
| 4.19 | `myclaw/gateway.py` | `Hub.drop`, `MessageIn` |
| 4.20 | `myclaw/gateway.py` | `post_message`, `list_sessions` (in `create_app`) |
| 4.21 | `myclaw/gateway.py` | `get_history`, `delete_session` (in `create_app`) |
| 4.22 | `myclaw/gateway.py` | `HOT_FIELDS`, `watch_config` |
| 4.23 | `myclaw/static/chat.html` | the `<script>` block |

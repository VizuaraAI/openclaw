# Chapter 3 code: sessions, memory, and personality

This folder holds MyClaw as it stands at the end of chapter 3: the chapter 2 agent with sessions that persist across restarts, a token meter that triggers compaction, workspace files that set its personality, and a long-term memory store with hybrid search.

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

```bash
python -m myclaw
```

The REPL now restores the last session and accepts the commands `/new`,
`/model`, `/status`, `/export`, and `/quit`. MyClaw keeps its state in
`~/.myclaw/` (sessions, the workspace files, and `memory.sqlite`). Set
`MYCLAW_HOME` in `.env` to use a different folder.

## Workspace files

The folder `workspace/` holds the workspace files that the chapter shows:
`AGENTS.md`, `SOUL.md`, and `USER.md`. Copy them into
`~/.myclaw/workspace/`, or into the `workspace` folder inside
`MYCLAW_HOME` if you set it, and edit them there:

```bash
mkdir -p ~/.myclaw/workspace
cp workspace/AGENTS.md workspace/SOUL.md workspace/USER.md ~/.myclaw/workspace/
```

`AGENTS.md` tells the agent to keep its daily log in
`~/.myclaw/workspace/memory/`. If you set `MYCLAW_HOME`, change that path
in your copy to the `workspace/memory` folder inside it.

`SOUL_B.md` is the second soul that section 3.3.2 compares with the
default one. To try it, copy it over `SOUL.md` in your workspace folder.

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
| `workspace/` | the example workspace files, and `SOUL_B.md`, the second soul from section 3.3.2 |
| `tests/` | the offline tests |

## Listings

Where each listing of the chapter lives in this folder.

| Listing | File | Code |
|---|---|---|
| 3.1 | `myclaw/config.py` | imports, `EMBED_MODEL`, `EMBED_DIM`, `CONTEXT_WINDOW`, `COMPACT_AT`, `FLUSH_MARGIN_TOKENS`, `home` |
| 3.2 | `myclaw/sessions.py` | imports, `SILENT_REPLY`, `_now`, `new_session_id` |
| 3.3 | `myclaw/sessions.py` | `to_jsonable`, `from_jsonable` |
| 3.4 | `myclaw/sessions.py` | `SessionStore` |
| 3.5 | `myclaw/sessions.py` | `session_key` |
| 3.6 | `myclaw/sessions.py` | `SessionStore._keymap`, `SessionStore._save_keymap` |
| 3.7 | `myclaw/sessions.py` | `SessionStore.resolve`, `SessionStore.reset` |
| 3.8 | `myclaw/sessions.py` | `Session` |
| 3.9 | `myclaw/sessions.py` | `Session._load` |
| 3.10 | `myclaw/sessions.py` | `Session.log_event`, `Session.append` |
| 3.11 | `myclaw/agent.py` | `AgentLoop.__init__` (excerpt) |
| 3.12 | `myclaw/sessions.py` | `TokenMeter` |
| 3.13 | `myclaw/agent.py` | `AgentLoop.run` |
| 3.14 | `myclaw/sessions.py` | `split_point` |
| 3.15 | `myclaw/sessions.py` | `render_transcript` |
| 3.16 | `myclaw/sessions.py` | `SUMMARY_PROMPT`, `summarize` |
| 3.17 | `myclaw/sessions.py` | `compact` |
| 3.18 | `myclaw/sessions.py` | `compact` |
| 3.19 | `myclaw/sessions.py` | `Session._apply_compaction` |
| 3.20 | `myclaw/tools.py` | `ToolRegistry.subset`, `ToolRegistry.limit_writes` |
| 3.21 | `myclaw/sessions.py` | `FLUSH_PROMPT`, `flush_memory` |
| 3.22 | `myclaw/sessions.py` | `maintain` |
| 3.23 | `myclaw/memory.py` | imports, `BOOTSTRAP_FILES`, `MAX_FILE_CHARS`, `HALF_LIFE_DAYS` |
| 3.24 | `myclaw/memory.py` | `Workspace` |
| 3.25 | `myclaw/memory.py` | `Workspace.system_prompt` |
| 3.26 | `myclaw/memory.py` | `embed` |
| 3.27 | `myclaw/memory.py` | `MemoryStore` |
| 3.28 | `myclaw/memory.py` | `MemoryStore.save` |
| 3.29 | `myclaw/memory.py` | `MemoryStore.count`, `MemoryStore._rows` |
| 3.30 | `myclaw/memory.py` | `MemoryStore.vector_search` |
| 3.31 | `myclaw/memory.py` | `MemoryStore.keyword_search` |
| 3.32 | `myclaw/memory.py` | `MemoryStore.search` |
| 3.33 | `myclaw/memory.py` | `register_memory_tools` (with `run_memory_save`, `run_memory_search`) |
| 3.34 | `myclaw/memory.py` | `register_memory_tools` |
| 3.35 | `myclaw/agent.py` | `DEFAULT_POLICIES` |
| 3.36 | `myclaw/repl.py` | imports |
| 3.37 | `myclaw/repl.py` | `build_agent` |
| 3.38 | `myclaw/repl.py` | `export_markdown`, `print_status` |
| 3.39 | `myclaw/repl.py` | `main` |
| 3.40 | `myclaw/repl.py` | `main` |
| 3.41 | `myclaw/repl.py` | `main` (excerpt) |

# Chapter 2 code: a terminal agent

This folder holds MyClaw as it stands at the end of chapter 2: a terminal agent that calls Gemini over HTTP, runs five tools through a typed registry, and loops until the model answers, with a permission gate and a circuit breaker on every tool call.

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

## Run

The chapter's milestone is the terminal agent:

```bash
python -m myclaw
```

The scripts behind the chapter's captures also run from this folder, for
example:

```bash
python worked_examples/ch02/raw_call.py
```

These scripts call the Gemini API and write their captures next to
themselves.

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
| `tests/` | the offline tests |
| `worked_examples/ch02/` | the scripts behind the chapter's captures, and the captures the chapter refers to |

## Listings

Where each listing of the chapter lives in this folder.

| Listing | File | Code |
|---|---|---|
| 2.1 | `myclaw/config.py` | `DEFAULT_MODEL`, `CHEAP_MODEL`, `GEMINI_BASE_URL`, `SHELL`, `load_gemini_keys` |
| 2.2 | `worked_examples/ch02/raw_call.py` | `main` (the listing shows its core) |
| 2.3 | `worked_examples/ch02/stream_capture.py` | `main` (the listing shows its core) |
| 2.4 | `myclaw/providers.py` | imports, `ProviderError` |
| 2.5 | `myclaw/providers.py` | `ToolCall`, `Usage`, `LLMResponse` |
| 2.6 | `myclaw/providers.py` | `LLMProvider` |
| 2.7 | `myclaw/providers.py` | `GeminiProvider` |
| 2.8 | `myclaw/providers.py` | `GeminiProvider._to_contents` |
| 2.9 | `myclaw/providers.py` | `GeminiProvider.generate` |
| 2.10 | `myclaw/providers.py` | `GeminiProvider.generate` |
| 2.11 | `myclaw/providers.py` | `GeminiProvider.stream` |
| 2.12 | `myclaw/providers.py` | `OpenAICompatProvider` (excerpt) |
| 2.13 | `myclaw/providers.py` | `OllamaProvider` (excerpt) |
| 2.14 | `myclaw/providers.py` | `GeminiProvider._post` |
| 2.15 | `myclaw/providers.py` | `FailoverProvider` |
| 2.16 | `myclaw/tools.py` | imports |
| 2.17 | `myclaw/tools.py` | `validate_args` |
| 2.18 | `myclaw/tools.py` | `Tool`, `ToolRegistry` |
| 2.19 | `myclaw/tools.py` | `ToolRegistry.execute` |
| 2.20 | `myclaw/tools.py` | `_kill_tree` |
| 2.21 | `myclaw/tools.py` | `run_exec` |
| 2.22 | `myclaw/tools.py` | `run_read_file`, `run_write_file` |
| 2.23 | `myclaw/tools.py` | `_RESULT_RE`, `run_web_search` |
| 2.24 | `myclaw/tools.py` | `run_web_fetch` |
| 2.25 | `myclaw/tools.py` | `_str_params`, `default_registry` |
| 2.26 | `myclaw/tools.py` | `default_registry` |
| 2.27 | `myclaw/agent.py` | imports, `EventFn` |
| 2.28 | `myclaw/agent.py` | `TurnStats` |
| 2.29 | `myclaw/agent.py` | `AgentLoop` |
| 2.30 | `myclaw/agent.py` | `AgentLoop.run` |
| 2.31 | `myclaw/agent.py` | `AgentLoop.run` |
| 2.32 | `myclaw/agent.py` | `AgentLoop.run` |
| 2.33 | `myclaw/agent.py` | `AgentLoop.last_reply` |
| 2.34 | `myclaw/agent.py` | `AgentLoop.post`, `AgentLoop._drain_steer` |
| 2.35 | `myclaw/agent.py` | `_tool_message` |
| 2.36 | `myclaw/agent.py` | `DEFAULT_POLICIES`, `_SHELL_META`, `PermissionGate` |
| 2.37 | `myclaw/agent.py` | `PermissionGate._allowlist`, `PermissionGate._entry_for`, `PermissionGate._covered`, `PermissionGate._remember` |
| 2.38 | `myclaw/agent.py` | `PermissionGate._audit`, `PermissionGate.check` |
| 2.39 | `myclaw/agent.py` | `PermissionGate._decide` |
| 2.40 | `myclaw/agent.py` | `CircuitBreaker` |
| 2.41 | `myclaw/repl.py` | imports, `SYSTEM_PROMPT`, `_print_event` |
| 2.42 | `myclaw/repl.py` | `build_agent`, `main` |
| 2.43 | `myclaw/__main__.py` | the whole file |

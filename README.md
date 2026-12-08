# Build OpenClaw From Scratch

This repository contains the code for the book *Build OpenClaw From Scratch*
(Manning) by Naman Dwivedi.

[Manning link: to be added]

The book builds MyClaw, a small autonomous agent in the style of OpenClaw,
in Python. MyClaw starts as a terminal program that sends a question to a
language model, runs the tools the model asks for, and loops until the
model answers. Each chapter then adds one component: sessions and memory
that persist across restarts, a gateway server that owns the agent,
channels such as Telegram, a heartbeat that lets the agent act on a
schedule, security boundaries, and a deployment that runs on your own
hardware around the clock.

To download the code:

```bash
git clone --depth 1 https://github.com/VizuaraAI/openclaw.git
```

## Table of contents

Each chapter folder holds the complete `myclaw` package as it stands at the
end of that chapter, including everything from earlier chapters. You can
copy one chapter folder anywhere and run it on its own.

| Chapter | Main code | Run it |
|---|---|---|
| Chapter 1: Understanding autonomous AI agents | [ch01](ch01) (no code) | |
| Chapter 2: Talking to an LLM, and making it act | [ch02/01_main-chapter-code](ch02/01_main-chapter-code) | `python -m myclaw` |
| Chapter 3: Sessions, memory, and personality | [ch03/01_main-chapter-code](ch03/01_main-chapter-code) | `python -m myclaw` |
| Chapter 4: The gateway | [ch04/01_main-chapter-code](ch04/01_main-chapter-code) | `python -m myclaw.gateway config.json` |
| Chapter 5: Channels and MCP | [ch05/01_main-chapter-code](ch05/01_main-chapter-code) | `python -m myclaw.gateway config.json` |
| Chapter 6: The heartbeat | Coming soon | |
| Chapter 7: Security, skills, and plugins | Coming soon | |
| Chapter 8: Running MyClaw in the real world | Coming soon | |

## Setup

The code needs Python 3.12 or later. Each chapter folder has its own
`requirements.txt`, so create one virtual environment per chapter folder:

```bash
cd ch04/01_main-chapter-code
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # on Windows: copy .env.example .env
```

Then open `.env` and put your Gemini API key in it. Chapter 2 explains how
to get a key and how MyClaw loads it.

On macOS, use Python from Homebrew for chapters 3 and later. The Python
from python.org cannot load SQLite extensions, and the memory store from
chapter 3 on needs one, sqlite-vec. Create the virtual environment with
it:

```bash
brew install python@3.12
$(brew --prefix python@3.12)/bin/python3.12 -m venv .venv
```

From chapter 3 on, MyClaw keeps its state in `~/.myclaw/`: the session
files, the workspace files, and the memory database. Every chapter folder
uses that same folder, so the chapters share sessions and memory unless you
clear `~/.myclaw/` between them. To keep a chapter separate, set
`MYCLAW_HOME` in that chapter's `.env` to a different folder. The
permission gate writes `allowlist.json` and `audit.log` into the folder you
run MyClaw from.

## Running the tests

Each chapter folder has offline tests for that chapter and every earlier
one. They use stub providers, so they need no API key and no network:

```bash
cd ch04/01_main-chapter-code
pytest
```

## Worked examples

The folder [worked_examples](worked_examples) holds the scripts that the
chapters name by path, such as `worked_examples/ch03/meter_demo.py`. Its
README says how to run each script and which ones need an API key.

## License

The code is released under the Apache License 2.0. See [LICENSE](LICENSE).

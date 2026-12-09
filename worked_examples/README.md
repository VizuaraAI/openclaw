# Worked examples

These are the scripts that the chapters name by path. Each one produced a
capture that the chapter prints. Each script imports the `myclaw` package
from its own chapter folder, so `worked_examples/ch03/meter_demo.py` runs
against `ch03/01_main-chapter-code/myclaw`.

## Setup

Run every script from the repository root. Use the virtual environment of
the chapter folder the script belongs to, and put your Gemini API key in
that folder's `.env`, as the chapter README describes. For example:

```bash
cd ch03/01_main-chapter-code
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then put your key in .env
cd ../..
python worked_examples/ch03/meter_demo.py
```

Each script writes its capture next to itself (`meter_demo.txt`, for
example), and the chapter 3 scripts keep their state in
`worked_examples/ch03/home/`, not in `~/.myclaw/`. Git ignores both.

## The scripts

| Script | Chapter | Needs an API key | What it does |
|---|---|---|---|
| `ch02/raw_call.py` | 2.1 | yes | sends one raw `generateContent` request with httpx and saves the request and response |
| `ch02/stream_capture.py` | 2.2 | yes | streams one reply over SSE and records when each chunk arrives; `--cheap` uses the flash model |
| `ch02/chat_v0.py` | 2.4 | yes | the minimal terminal chat; type `/quit` or an empty line to stop |
| `ch02/registry_demo.py` | 2.5 | no | runs the tool registry against four failing tool calls |
| `ch03/setup_home.py` | 3.3 | no | creates `worked_examples/ch03/home/workspace/` from the example files in `ch03/01_main-chapter-code/workspace/` |
| `ch03/meter_demo.py` | 3.2 | yes | compares the token meter's estimate with the prompt tokens the API reports |
| `ch03/soul_contrast.py` | 3.3 | yes | asks one question in two new sessions under two `SOUL.md` files; it runs `setup_home.py` first if the workspace is missing, and writes today's daily log |
| `ch03/memory_search_demo.py` | 3.4 | yes | saves ten memories and compares vector, keyword, and hybrid search |
| `ch04/ws_client.py` | 4.5 | no (the gateway uses its own key) | a terminal WebSocket client for the gateway |

The replies you get will differ from the printed captures, because the
model does not answer the same way twice.

The chapter's `soul_contrast.py` capture ran after the memory flush of
section 3.2 had written the owner's facts into the daily log, so both
replies cite the Saturday plan from it. The script recreates that state:
before it asks, it writes today's daily log into its home with the facts
the flush saved, worded as in the chapter's compaction capture. If the
home already has a log for today, the script leaves it as it is.

To use `ws_client.py`, start the chapter 4 gateway first, then connect
with the token from its `config.json`:

```bash
cd ch04/01_main-chapter-code
python -m myclaw.gateway config.json
# in a second terminal, from the repository root:
python worked_examples/ch04/ws_client.py --token YOUR_TOKEN --send "hello"
```

## Tests

The offline smoke tests check that every script starts from a clean clone
and run the scripts that need no API key. They also run
`soul_contrast.py` with a stand-in for the API and check that today's
daily log is in both system prompts:

```bash
pip install -r ch04/01_main-chapter-code/requirements.txt
pytest worked_examples
```

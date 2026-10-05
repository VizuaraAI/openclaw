"""Capture one connect exchange verbatim: the frame a client sends
first, and the echo the gateway answers with.

Run from the repo root with the gateway up on 127.0.0.1:8787:
    python worked_examples/ch04/connect_frame.py > \
        worked_examples/ch04/connect_frame.txt
"""

import asyncio
import json
import sys
from pathlib import Path

from websockets.asyncio.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TOKEN = "tok-web-demo-4f2a"


async def main() -> None:
    frame = {
        "type": "connect",
        "token": TOKEN,
        "peer": "owner",
        "scope": "main",
    }
    async with connect("ws://127.0.0.1:8787/ws") as ws:
        sent = json.dumps(frame)
        await ws.send(sent)
        print(f"-> {sent}")
        echo = await asyncio.wait_for(ws.recv(), timeout=10)
        print(f"<- {echo}")


if __name__ == "__main__":
    asyncio.run(main())

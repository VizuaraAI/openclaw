"""A terminal WebSocket client for the MyClaw gateway.

Speaks the five-frame protocol: sends a connect frame first, then
message frames, and prints every frame it receives with a
millisecond timestamp so captures show real timings.

Examples (from the repo root):
    python worked_examples/ch04/ws_client.py --token TOK \
        --send "hello there"
    python worked_examples/ch04/ws_client.py --token TOK \
        --peer alice --scope per-peer --send "hi" --label alice
"""

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect


def stamp() -> str:
    t = time.time()
    base = time.strftime("%H:%M:%S", time.localtime(t))
    return f"{base}.{int(t * 1000) % 1000:03d}"


def show(label: str, frame: dict) -> None:
    kind = frame.get("type")
    if kind == "connect":
        body = (
            f"ok session={frame['session']} "
            f"messages={frame['messages']} model={frame['model']}"
        )
    elif kind == "response":
        body = (
            f"text={frame['text']!r} "
            f"tokens={frame['usage']['total']} "
            f"queued_ms={frame['queued_ms']} "
            f"turn_s={frame['turn_s']}"
        )
    elif kind == "tool_event":
        data = frame["data"]
        detail = (
            data.get("tool")
            or data.get("text")
            or data.get("reason")
            or ""
        )
        body = f"{frame['event']} {detail}"
    else:
        body = frame.get("error", json.dumps(frame))
    print(f"[{stamp()}] {label} <- {kind}: {body}", flush=True)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://127.0.0.1:8787/ws")
    ap.add_argument("--token", required=True)
    ap.add_argument("--peer", default="owner")
    ap.add_argument("--scope", default="main")
    ap.add_argument("--send", action="append", default=[])
    ap.add_argument("--label", default="client")
    ap.add_argument("--wait", type=float, default=45.0)
    ap.add_argument("--responses", type=int, default=1)
    ap.add_argument("--start-delay", type=float, default=0.0)
    ap.add_argument("--disconnect-after", type=float, default=None)
    ap.add_argument("--raw", action="store_true")
    args = ap.parse_args()

    if args.start_delay:
        await asyncio.sleep(args.start_delay)
    async with connect(args.url) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "connect",
                    "token": args.token,
                    "peer": args.peer,
                    "scope": args.scope,
                }
            )
        )
        for text in args.send:
            await ws.send(
                json.dumps({"type": "message", "text": text})
            )
            print(
                f"[{stamp()}] {args.label} -> message: {text!r}",
                flush=True,
            )
        deadline = time.time() + args.wait
        cutoff = (
            time.time() + args.disconnect_after
            if args.disconnect_after is not None
            else None
        )
        while time.time() < deadline:
            if cutoff and time.time() >= cutoff:
                print(
                    f"[{stamp()}] {args.label} "
                    "!! closing the socket mid-turn",
                    flush=True,
                )
                return
            try:
                raw = await asyncio.wait_for(
                    ws.recv(), timeout=0.2
                )
            except asyncio.TimeoutError:
                continue
            except Exception as exc:
                print(
                    f"[{stamp()}] {args.label} "
                    f"!! connection lost: {exc}",
                    flush=True,
                )
                return
            frame = json.loads(raw)
            if args.raw:
                print(
                    f"[{stamp()}] {args.label} <- {raw}",
                    flush=True,
                )
            else:
                show(args.label, frame)
            if frame.get("type") == "response":
                args.responses -= 1
                if args.responses <= 0:
                    deadline = min(deadline, time.time() + 2.0)


if __name__ == "__main__":
    asyncio.run(main())

from myclaw import config
from myclaw.agent import AgentLoop, PermissionGate
from myclaw.providers import GeminiProvider
from myclaw.tools import default_registry

SYSTEM_PROMPT = (
    "You are MyClaw, a personal assistant running on the owner's "
    "machine. You can use the provided tools to act on their behalf. "
    "Prefer checking real data over guessing; keep replies short."
)


def _print_event(kind: str, data: dict) -> None:
    if kind == "call":
        call = data["call"]
        print(f"  [tool] {call.name} {call.args}")
    elif kind == "result":
        result = str(data["result"])
        if len(result) > 200:
            result = result[:200] + "..."
        print(f"  [{data['how']}] -> {result}")
    elif kind == "trip":
        print(f"  [breaker] {data['reason']}")
    elif kind == "steer":
        print(f"  [steer] picked up: {data['text']!r}")


def build_agent() -> AgentLoop:
    """Wire provider, registry, and gate into a ready agent."""
    return AgentLoop(
        provider=GeminiProvider(),
        registry=default_registry(),
        gate=PermissionGate(ask_fn=input),
        system_prompt=SYSTEM_PROMPT,
        on_event=_print_event,
    )


def main() -> None:
    agent = build_agent()
    print(f"MyClaw terminal agent (model: {config.DEFAULT_MODEL})")
    print(f"tools: {', '.join(agent.registry.names())}")
    print("Type a message, or /quit to exit.")
    while True:
        try:
            line = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/quit", "/exit"):
            break
        stats = agent.run(line)
        print(f"\nmyclaw> {agent.last_reply}")
        print(
            f"  (model calls: {stats.model_calls}, "
            f"tool runs: {stats.tool_runs}, "
            f"tokens: {stats.usage.total}, "
            f"time: {stats.latency_s:.1f}s)"
        )


if __name__ == "__main__":
    main()

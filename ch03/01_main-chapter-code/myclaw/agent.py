from __future__ import annotations

import json
import queue
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from myclaw.providers import LLMProvider, ToolCall, Usage
from myclaw.tools import ToolRegistry

EventFn = Callable[[str, dict[str, Any]], None]

DEFAULT_POLICIES = {
    "exec": "ask",
    "write_file": "ask",
    "read_file": "record",
    "web_search": "silent",
    "web_fetch": "silent",
    "memory_save": "record",
    "memory_search": "silent",
}

_SHELL_META = re.compile(r"[;&|`$()]")


class PermissionGate:
    """Decide, per tool call, whether to run silently, run and
    record, or stop and ask the owner first. Every decision,
    whatever the tier, is appended to the audit log."""

    def __init__(
        self,
        policies: dict[str, str] | None = None,
        allowlist_path: Path | str = "allowlist.json",
        ask_fn: Callable[[str], str] | None = None,
        audit_path: Path | str = "audit.log",
    ) -> None:
        self.policies = dict(policies or DEFAULT_POLICIES)
        self.allowlist_path = Path(allowlist_path)
        self.ask_fn = ask_fn or (
            lambda prompt: "n"
        )
        self.audit_path = Path(audit_path)

    def _allowlist(self) -> list[str]:
        if self.allowlist_path.exists():
            return json.loads(
                self.allowlist_path.read_text(encoding="utf-8")
            )
        return []

    def _entry_for(self, command: str) -> str:
        """What answering always stores: the command's first word,
        or the exact command when it chains or substitutes."""
        if _SHELL_META.search(command):
            return command
        return command.split()[0]

    def _covered(self, command: str) -> bool:
        """Whether a stored entry approves this command. Commands
        with shell metacharacters match only their exact text."""
        entries = self._allowlist()
        if _SHELL_META.search(command):
            return command in entries
        words = command.split()
        return bool(words) and words[0] in entries

    def _remember(self, entry: str) -> None:
        entries = self._allowlist()
        if entry not in entries:
            entries.append(entry)
            self.allowlist_path.write_text(
                json.dumps(entries, indent=2), encoding="utf-8"
            )

    def _audit(self, call: ToolCall, how: str,
               allowed: bool) -> None:
        """One JSON line per decision, every tier included."""
        line = json.dumps(
            {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "tool": call.name,
                "args": json.dumps(call.args)[:200],
                "decision": how,
                "allowed": allowed,
            }
        )
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def check(self, call: ToolCall) -> tuple[bool, str]:
        """Return (allowed, how): how is the tier that decided."""
        allowed, how = self._decide(call)
        self._audit(call, how, allowed)
        return allowed, how

    def _decide(self, call: ToolCall) -> tuple[bool, str]:
        tier = self.policies.get(call.name, "ask")
        if tier in ("silent", "record"):
            return True, tier
        command = str(call.args.get("command", ""))
        if call.name == "exec" and command:
            if self._covered(command):
                return True, f"allowlist:{self._entry_for(command)}"
        summary = command or json.dumps(call.args)[:80]
        answer = self.ask_fn(
            f"MyClaw wants to run {call.name}: {summary!r}. "
            "Allow? [y]es / [n]o / [a]lways: "
        )
        answer = answer.strip().lower()[:1]
        if answer == "a" and call.name == "exec" and command:
            self._remember(self._entry_for(command))
            return True, "ask:always"
        return (answer in ("y", "a")), f"ask:{answer or 'n'}"


class CircuitBreaker:
    """Stop runaway loops: an iteration cap plus a repeat
    detector."""

    def __init__(
        self, max_iterations: int = 12, max_repeats: int = 3
    ) -> None:
        self.max_iterations = max_iterations
        self.max_repeats = max_repeats
        self._last: str | None = None
        self._streak = 0

    def record(self, call: ToolCall) -> str | None:
        """Note one tool call; return a trip reason or None."""
        signature = call.name + json.dumps(call.args, sort_keys=True)
        if signature == self._last:
            self._streak += 1
        else:
            self._last, self._streak = signature, 1
        if self._streak >= self.max_repeats:
            return (
                f"identical call repeated {self._streak} times: "
                f"{call.name} {json.dumps(call.args)[:80]}"
            )
        return None

    def reset(self) -> None:
        self._last, self._streak = None, 0


@dataclass
class TurnStats:
    """What one user turn cost."""

    model_calls: int = 0
    tool_runs: int = 0
    latency_s: float = 0.0
    usage: Usage = field(default_factory=Usage)


class AgentLoop:
    """The ReAct loop: call the model, execute what it asks, feed
    the results back, and stop when it answers in text (or a rail
    trips)."""

    def __init__(
        self,
        provider: LLMProvider,
        registry: ToolRegistry,
        gate: PermissionGate | None = None,
        breaker: CircuitBreaker | None = None,
        system_prompt: str = "",
        on_event: EventFn | None = None,
        session: Any | None = None,
        max_turn_tokens: int | None = None,
    ) -> None:
        self.provider = provider
        self.registry = registry
        self.gate = gate or PermissionGate()
        self.breaker = breaker or CircuitBreaker()
        self.system_prompt = system_prompt
        self.on_event = on_event or (lambda kind, data: None)
        self.steer: queue.Queue[str] = queue.Queue()
        self.session = session
        self.max_turn_tokens = max_turn_tokens
        self.history: list[dict[str, Any]] = (
            session.messages if session else []
        )

    def remember(self, message: dict[str, Any]) -> None:
        """Append to history; with a session attached, the message
        also becomes a line in the session file."""
        if self.session:
            self.session.append(message)
        else:
            self.history.append(message)

    def post(self, text: str) -> None:
        """Queue a message for the loop to pick up between
        iterations. Safe to call from another thread; this is the
        entry point the gateway will use in chapter 4."""
        self.steer.put(text)

    def _drain_steer(self) -> None:
        while not self.steer.empty():
            text = self.steer.get()
            self.remember({"role": "user", "content": text})
            self.on_event("steer", {"text": text})

    def run(self, user_message: str) -> TurnStats:
        """Run one user turn to completion; return what it cost."""
        stats = TurnStats()
        start = time.perf_counter()
        self.breaker.reset()
        self.remember({"role": "user", "content": user_message})

        for iteration in range(1, self.breaker.max_iterations + 1):
            self._drain_steer()
            response = self.provider.generate(
                self.history,
                tools=self.registry.declarations(),
                system=self.system_prompt,
            )
            stats.model_calls += 1
            stats.usage.add(response.usage)
            if self.session:
                self.session.meter.observe_usage(
                    response.usage.prompt
                )
            self.remember(response.message)

            if not response.tool_calls:
                self.on_event("text", {"text": response.text})
                break

            if (
                self.max_turn_tokens is not None
                and stats.usage.total > self.max_turn_tokens
            ):
                reason = (
                    "turn token budget exceeded: "
                    f"{stats.usage.total} > {self.max_turn_tokens}"
                )
                self.on_event("trip", {"reason": reason})
                for call in response.tool_calls:
                    self.remember(
                        _tool_message(
                            call, {"error": f"stopped: {reason}"}
                        )
                    )
                self.remember(
                    {
                        "role": "assistant",
                        "content": f"[token budget] {reason}",
                    }
                )
                break

            for call in response.tool_calls:
                self.on_event("call", {"call": call})
                trip = self.breaker.record(call)
                if trip:
                    self.on_event("trip", {"reason": trip})
                    self.remember(
                        _tool_message(
                            call, {"error": f"stopped: {trip}"}
                        )
                    )
                    self.remember(
                        {
                            "role": "assistant",
                            "content": f"[circuit breaker] {trip}",
                        }
                    )
                    stats.latency_s = time.perf_counter() - start
                    return stats
                allowed, how = self.gate.check(call)
                if allowed:
                    result = self.registry.execute(call)
                    stats.tool_runs += 1
                else:
                    result = {
                        "error": "the owner denied permission "
                        "for this call"
                    }
                self.on_event(
                    "result",
                    {"call": call, "how": how, "result": result},
                )
                self.remember(_tool_message(call, result))
        else:
            reason = (
                f"iteration cap ({self.breaker.max_iterations}) reached"
            )
            self.on_event("trip", {"reason": reason})
            self.remember(
                {"role": "assistant", "content": f"[stopped] {reason}"}
            )

        stats.latency_s = time.perf_counter() - start
        return stats

    @property
    def last_reply(self) -> str:
        """The newest assistant text in the history."""
        for msg in reversed(self.history):
            if msg["role"] == "assistant" and msg.get("content"):
                return msg["content"]
        return ""


def _tool_message(
    call: ToolCall, result: dict[str, Any]
) -> dict[str, Any]:
    return {
        "role": "tool",
        "name": call.name,
        "call_id": call.id,
        "content": result,
    }

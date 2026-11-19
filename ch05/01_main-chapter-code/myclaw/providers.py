import base64
import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Iterator

import httpx

from myclaw import config


class ProviderError(RuntimeError):
    """Raised when a provider gives up after retries."""


@dataclass
class ToolCall:
    """One tool invocation requested by the model."""

    name: str
    args: dict[str, Any]
    id: str | None = None


@dataclass
class Usage:
    """Token counts for one model call, from the API's own metadata."""

    prompt: int = 0
    thoughts: int = 0
    output: int = 0
    total: int = 0

    def add(self, other: "Usage") -> None:
        self.prompt += other.prompt
        self.thoughts += other.thoughts
        self.output += other.output
        self.total += other.total


@dataclass
class LLMResponse:
    """What a provider returns for one call."""

    text: str
    tool_calls: list[ToolCall]
    message: dict[str, Any]
    usage: Usage
    finish_reason: str | None
    latency_s: float
    model: str


class LLMProvider(ABC):
    """The one interface the rest of MyClaw talks to."""

    @abstractmethod
    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> LLMResponse:
        """Send the conversation; return the model's next turn."""

    def stream(
        self,
        messages: list[dict[str, Any]],
        system: str | None = None,
    ) -> Iterator[str]:
        """Yield the reply in pieces. Default: one piece."""
        yield self.generate(messages, system=system).text


MEDIA_MARKER = re.compile(r"\[(?:image|audio): (media/[\w.-]+)\]")
MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ogg": "audio/ogg",
    ".mp3": "audio/mpeg",
}


def media_parts(text: str) -> list[dict[str, Any]]:
    """Inline every file a message's media markers point at."""
    parts = []
    for rel in MEDIA_MARKER.findall(text):
        path = config.home() / rel
        mime = MIME_TYPES.get(path.suffix)
        if mime is None or not path.is_file():
            continue
        data = base64.b64encode(path.read_bytes()).decode()
        parts.append(
            {"inlineData": {"mimeType": mime, "data": data}}
        )
    return parts


class GeminiProvider(LLMProvider):
    """Google Gemini via the native v1beta REST API, no SDK."""

    def __init__(
        self,
        model: str = config.DEFAULT_MODEL,
        keys: list[str] | None = None,
        max_attempts: int = 4,
    ) -> None:
        self.model = model
        self.keys = keys or config.load_gemini_keys()
        self.max_attempts = max_attempts
        self._key_index = 0

    def _to_contents(
        self, messages: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Map neutral history messages to Gemini 'contents' turns."""
        contents = []
        users = [i for i, m in enumerate(messages) if m["role"] == "user"]
        newest = users[-1] if users else -1
        for i, msg in enumerate(messages):
            role = msg["role"]
            if role == "assistant" and msg.get("tool_calls"):
                if msg.get("raw_format") == "gemini":
                    contents.append(msg["raw"])
                else:
                    parts = [
                        {"functionCall": {"name": c.name, "args": c.args}}
                        for c in msg["tool_calls"]
                    ]
                    contents.append({"role": "model", "parts": parts})
            elif role == "assistant":
                contents.append(
                    {"role": "model", "parts": [{"text": msg["content"]}]}
                )
            elif role == "tool":
                part = {
                    "functionResponse": {
                        "name": msg["name"],
                        "response": msg["content"],
                    }
                }
                if msg.get("call_id"):
                    part["functionResponse"]["id"] = msg["call_id"]
                contents.append({"role": "user", "parts": [part]})
            else:
                parts = [{"text": msg["content"]}]
                if i == newest:
                    parts += media_parts(msg["content"])
                contents.append({"role": "user", "parts": parts})
        return contents

    def _post(
        self, url: str, payload: dict[str, Any]
    ) -> tuple[dict, float]:
        """POST with key rotation: retry on 429 and on a dead key."""
        last_error = "no attempt made"
        for attempt in range(1, self.max_attempts + 1):
            key = self.keys[self._key_index]
            start = time.perf_counter()
            response = httpx.post(
                url,
                headers={"x-goog-api-key": key},
                json=payload,
                timeout=120.0,
            )
            latency = time.perf_counter() - start
            if response.status_code == 200:
                return response.json(), latency
            last_error = (
                f"HTTP {response.status_code}: {response.text[:200]}"
            )
            dead_key = (
                response.status_code == 400
                and "API key not valid" in response.text
            )
            if response.status_code != 429 and not dead_key:
                response.raise_for_status()
            self._key_index = (self._key_index + 1) % len(self.keys)
            if attempt == self.max_attempts:
                break
            wait = 0
            if response.status_code == 429:
                wait = min(2**attempt, 30)
                retry_after = response.headers.get("retry-after")
                if retry_after and retry_after.isdigit():
                    wait = min(int(retry_after), 60)
            print(
                f"[provider] HTTP {response.status_code}; "
                f"attempt {attempt}/{self.max_attempts}, "
                f"next key, waiting {wait}s"
            )
            if wait:
                time.sleep(wait)
        raise ProviderError(
            f"Gemini gave up after {self.max_attempts} attempts "
            f"({last_error})"
        )

    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> LLMResponse:
        url = (
            f"{config.GEMINI_BASE_URL}/models/"
            f"{self.model}:generateContent"
        )
        payload: dict[str, Any] = {"contents": self._to_contents(messages)}
        if system:
            payload["system_instruction"] = {"parts": [{"text": system}]}
        if tools:
            payload["tools"] = [{"functionDeclarations": tools}]
        data, latency = self._post(url, payload)

        candidate = data["candidates"][0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts)
        calls = [
            ToolCall(
                name=p["functionCall"]["name"],
                args=p["functionCall"].get("args", {}),
                id=p["functionCall"].get("id"),
            )
            for p in parts
            if "functionCall" in p
        ]
        if calls:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": calls,
                "raw": candidate["content"],
                "raw_format": "gemini",
            }
        else:
            message = {"role": "assistant", "content": text}

        meta = data.get("usageMetadata", {})
        usage = Usage(
            prompt=meta.get("promptTokenCount", 0),
            thoughts=meta.get("thoughtsTokenCount", 0),
            output=meta.get("candidatesTokenCount", 0),
            total=meta.get("totalTokenCount", 0),
        )
        return LLMResponse(
            text=text,
            tool_calls=calls,
            message=message,
            usage=usage,
            finish_reason=candidate.get("finishReason"),
            latency_s=round(latency, 2),
            model=self.model,
        )

    def stream(
        self,
        messages: list[dict[str, Any]],
        system: str | None = None,
    ) -> Iterator[str]:
        """Yield text chunks from the SSE streaming endpoint."""
        url = (
            f"{config.GEMINI_BASE_URL}/models/"
            f"{self.model}:streamGenerateContent?alt=sse"
        )
        payload: dict[str, Any] = {
            "contents": self._to_contents(messages)
        }
        if system:
            payload["system_instruction"] = {"parts": [{"text": system}]}
        key = self.keys[self._key_index]
        with httpx.stream(
            "POST",
            url,
            headers={"x-goog-api-key": key},
            json=payload,
            timeout=120.0,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                chunk = json.loads(line[len("data: ") :])
                candidates = chunk.get("candidates", [])
                if not candidates:
                    continue
                for part in candidates[0]["content"].get("parts", []):
                    if part.get("text"):
                        yield part["text"]


class OpenAICompatProvider(LLMProvider):
    """OpenAI and every endpoint that speaks its chat/completions API.

    Works against api.openai.com, Gemini's compatibility endpoint,
    a local Ollama server's /v1, and 20+ other services: same class,
    different base_url.
    """

    def __init__(self, base_url: str, model: str, api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key

    def _to_messages(
        self,
        messages: list[dict[str, Any]],
        system: str | None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if system:
            out.append({"role": "system", "content": system})
        for msg in messages:
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                if msg.get("raw_format") == "openai":
                    out.append(msg["raw"])
                else:
                    out.append(
                        {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": c.id or f"call_{i}",
                                    "type": "function",
                                    "function": {
                                        "name": c.name,
                                        "arguments": json.dumps(c.args),
                                    },
                                }
                                for i, c in enumerate(msg["tool_calls"])
                            ],
                        }
                    )
            elif msg["role"] == "tool":
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.get("call_id") or "",
                        "content": json.dumps(msg["content"]),
                    }
                )
            else:
                out.append(
                    {"role": msg["role"], "content": msg["content"]}
                )
        return out

    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_messages(messages, system),
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "function": t} for t in tools
            ]
        start = time.perf_counter()
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
            timeout=120.0,
        )
        latency = time.perf_counter() - start
        response.raise_for_status()
        data = response.json()

        reply = data["choices"][0]["message"]
        text = reply.get("content") or ""
        calls = [
            ToolCall(
                name=tc["function"]["name"],
                args=json.loads(tc["function"]["arguments"] or "{}"),
                id=tc.get("id"),
            )
            for tc in reply.get("tool_calls") or []
        ]
        if calls:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": calls,
                "raw": reply,
                "raw_format": "openai",
            }
        else:
            message = {"role": "assistant", "content": text}

        meta = data.get("usage", {})
        usage = Usage(
            prompt=meta.get("prompt_tokens", 0),
            output=meta.get("completion_tokens", 0),
            total=meta.get("total_tokens", 0),
        )
        return LLMResponse(
            text=text,
            tool_calls=calls,
            message=message,
            usage=usage,
            finish_reason=data["choices"][0].get("finish_reason"),
            latency_s=round(latency, 2),
            model=self.model,
        )


class OllamaProvider(LLMProvider):
    """A local model served by Ollama, via its native /api/chat."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")

    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> LLMResponse:
        chat: list[dict[str, Any]] = []
        if system:
            chat.append({"role": "system", "content": system})
        for msg in messages:
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                chat.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": c.name,
                                    "arguments": c.args,
                                }
                            }
                            for c in msg["tool_calls"]
                        ],
                    }
                )
            elif msg["role"] == "tool":
                chat.append(
                    {
                        "role": "tool",
                        "content": json.dumps(msg["content"]),
                    }
                )
            else:
                chat.append(
                    {"role": msg["role"], "content": msg["content"]}
                )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": chat,
            "stream": False,
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "function": t} for t in tools
            ]
        start = time.perf_counter()
        response = httpx.post(
            f"{self.base_url}/api/chat", json=payload, timeout=300.0
        )
        latency = time.perf_counter() - start
        response.raise_for_status()
        data = response.json()

        reply = data["message"]
        text = reply.get("content") or ""
        calls = [
            ToolCall(
                name=tc["function"]["name"],
                args=tc["function"].get("arguments", {}),
            )
            for tc in reply.get("tool_calls") or []
        ]
        if calls:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": calls,
            }
        else:
            message = {"role": "assistant", "content": text}
        usage = Usage(
            prompt=data.get("prompt_eval_count", 0),
            output=data.get("eval_count", 0),
            total=data.get("prompt_eval_count", 0)
            + data.get("eval_count", 0),
        )
        return LLMResponse(
            text=text,
            tool_calls=calls,
            message=message,
            usage=usage,
            finish_reason="stop" if data.get("done") else None,
            latency_s=round(latency, 2),
            model=self.model,
        )


class FailoverProvider(LLMProvider):
    """Try a list of providers in order until one succeeds."""

    def __init__(self, providers: list[LLMProvider]) -> None:
        if not providers:
            raise ValueError(
                "FailoverProvider needs at least one provider"
            )
        self.providers = providers

    def _fail_over(self, exc: Exception) -> bool:
        """Whether this error moves us to the next provider."""
        if isinstance(exc, httpx.TimeoutException):
            return False
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code >= 500
        return isinstance(
            exc, (httpx.TransportError, ProviderError)
        )

    def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
    ) -> LLMResponse:
        errors = []
        for provider in self.providers:
            try:
                return provider.generate(messages, tools, system)
            except (httpx.HTTPError, ProviderError) as exc:
                if not self._fail_over(exc):
                    raise
                errors.append(f"{type(provider).__name__}: {exc}")
                print(f"[failover] {errors[-1]}")
        raise ProviderError(
            "all providers failed: " + "; ".join(errors)
        )

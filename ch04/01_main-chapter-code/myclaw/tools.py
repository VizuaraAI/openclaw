import html
import os
import re
import signal
import subprocess
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx

from myclaw import config
from myclaw.providers import ToolCall

_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate_args(
    schema: dict[str, Any], args: dict[str, Any]
) -> str | None:
    """Check args against a JSON Schema subset; return an error or
    None."""
    if not isinstance(args, dict):
        return f"arguments must be an object, got {type(args).__name__}"
    for name in schema.get("required", []):
        if name not in args:
            return f"missing required argument '{name}'"
    properties = schema.get("properties", {})
    for name, value in args.items():
        if name not in properties:
            return f"unknown argument '{name}'"
        spec = properties[name]
        expected = _TYPES.get(spec.get("type", ""))
        if expected and not isinstance(value, expected):
            return (
                f"argument '{name}' should be {spec['type']}, "
                f"got {type(value).__name__}"
            )
        if isinstance(value, bool) and spec.get("type") in (
            "integer",
            "number",
        ):
            return f"argument '{name}' should be {spec['type']}"
        if "enum" in spec and value not in spec["enum"]:
            return f"argument '{name}' must be one of {spec['enum']}"
    return None


@dataclass
class Tool:
    """One callable capability, described well enough for a model."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., dict[str, Any]]


class ToolRegistry:
    """Owns every tool the agent may call."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools)

    def declarations(self) -> list[dict[str, Any]]:
        """The functionDeclarations block sent with every call."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            }
            for t in self._tools.values()
        ]

    def subset(self, names: set[str]) -> "ToolRegistry":
        """A registry containing only the named tools."""
        registry = ToolRegistry()
        for name, tool in self._tools.items():
            if name in names:
                registry.register(tool)
        return registry

    def limit_writes(self, target: Path) -> None:
        """Make write_file refuse every path except target."""
        tool = self._tools["write_file"]

        def handler(path: str, content: str) -> dict[str, Any]:
            if Path(path).expanduser().resolve() != target.resolve():
                return {
                    "error": "this turn may write only "
                    f"{target.as_posix()}"
                }
            return tool.handler(path, content)

        self._tools["write_file"] = Tool(
            tool.name, tool.description, tool.parameters, handler
        )

    def execute(self, call: ToolCall) -> dict[str, Any]:
        """Validate and run one tool call; errors become results."""
        tool = self._tools.get(call.name)
        if tool is None:
            return {
                "error": f"unknown tool '{call.name}'; "
                f"available: {', '.join(self._tools)}"
            }
        problem = validate_args(tool.parameters, call.args)
        if problem:
            return {"error": f"invalid arguments: {problem}"}
        try:
            return tool.handler(**call.args)
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the command and every process it started."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
        )
    else:
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=5)


def run_exec(command: str, timeout: int = 30) -> dict[str, Any]:
    """Run a shell command; return exit code and merged output."""
    if config.SHELL:
        invocation: list[str] | str = [config.SHELL, "-c", command]
        use_shell = False
    else:
        invocation = command
        use_shell = True
    proc = subprocess.Popen(
        invocation,
        shell=use_shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=(os.name != "nt"),
    )
    try:
        output, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        return {
            "error": f"command timed out after {timeout}s; "
            "its process tree was killed"
        }
    output = (output or "").strip()
    if len(output) > 4000:
        output = output[:4000] + "\n[truncated]"
    return {"exit_code": proc.returncode, "output": output}


def run_read_file(path: str, max_bytes: int = 20000) -> dict[str, Any]:
    """Read a text file from disk, capped at max_bytes bytes."""
    file = Path(path).expanduser()
    if not file.is_file():
        return {"error": f"no such file: {path}"}
    data = file.read_bytes()
    truncated = len(data) > max_bytes
    content = data[:max_bytes].decode("utf-8", errors="replace")
    return {
        "content": content,
        "truncated": truncated,
    }


def run_write_file(path: str, content: str) -> dict[str, Any]:
    """Write text to a file, creating parent folders as needed."""
    file = Path(path).expanduser()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")
    return {"written_bytes": len(content.encode("utf-8"))}


_RESULT_RE = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.DOTALL,
)


def run_web_search(query: str, max_results: int = 5) -> dict[str, Any]:
    """Search the web via DuckDuckGo's HTML endpoint (no API key)."""
    response = httpx.post(
        "https://html.duckduckgo.com/html/",
        data={"q": query},
        headers={"User-Agent": "Mozilla/5.0 (myclaw)"},
        timeout=30.0,
        follow_redirects=True,
    )
    if response.status_code != 200:
        return {"error": f"search returned HTTP {response.status_code}"}
    results = []
    for href, title_html in _RESULT_RE.findall(response.text):
        url = href
        if "uddg=" in href:
            query_string = urllib.parse.urlparse(href).query
            url = urllib.parse.parse_qs(query_string).get(
                "uddg", [href]
            )[0]
        title = html.unescape(re.sub(r"<[^>]+>", "", title_html))
        results.append({"title": title.strip(), "url": url})
        if len(results) >= max_results:
            break
    return {"results": results}


def run_web_fetch(url: str, max_chars: int = 4000) -> dict[str, Any]:
    """Fetch a URL and reduce the page to readable text."""
    response = httpx.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (myclaw)"},
        timeout=30.0,
        follow_redirects=True,
    )
    text = response.text
    text = re.sub(
        r"<(script|style)[^>]*>.*?</\1>",
        " ",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return {
        "status": response.status_code,
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
    }


def _str_params(**props: str) -> dict[str, Any]:
    """A JSON Schema object of required string properties."""
    return {
        "type": "object",
        "properties": {
            name: {"type": "string", "description": desc}
            for name, desc in props.items()
        },
        "required": list(props),
    }


def default_registry() -> ToolRegistry:
    """The registry with all five built-in tools registered."""
    registry = ToolRegistry()
    for tool in (
        Tool(
            "exec",
            "Run a shell command on the owner's machine and "
            "return its exit code and output.",
            _str_params(command="The shell command to run."),
            run_exec,
        ),
        Tool(
            "read_file",
            "Read a text file and return its content.",
            _str_params(path="Path of the file to read."),
            run_read_file,
        ),
        Tool(
            "write_file",
            "Write text content to a file on disk.",
            _str_params(
                path="Path of the file to write.",
                content="The full text to write.",
            ),
            run_write_file,
        ),
        Tool(
            "web_search",
            "Search the web and return result titles and URLs.",
            _str_params(query="The search query."),
            run_web_search,
        ),
        Tool(
            "web_fetch",
            "Fetch one web page and return its readable text.",
            _str_params(url="The URL to fetch."),
            run_web_fetch,
        ),
    ):
        registry.register(tool)
    return registry

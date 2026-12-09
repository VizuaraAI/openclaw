"""Offline smoke tests for the worked examples.

Each test runs the scripts in a temporary copy of the repo that holds
only the chapter code and the scripts, as in a clean clone. The API key
variables are set to empty strings, so no test can reach the API.
"""

import ast
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
CHAPTERS = ("ch02", "ch03", "ch04")

API_SCRIPTS = [
    "ch02/raw_call.py",
    "ch02/stream_capture.py",
    "ch02/chat_v0.py",
    "ch03/meter_demo.py",
    "ch03/soul_contrast.py",
    "ch03/memory_search_demo.py",
]


@pytest.fixture
def clone(tmp_path):
    """The chapter code and the scripts, without any .env or state."""
    skip = shutil.ignore_patterns("__pycache__", "home", "*.txt", "*.json")
    for chapter in CHAPTERS:
        code = ROOT / chapter / "01_main-chapter-code"
        for part in ("myclaw", "workspace"):
            if (code / part).is_dir():
                shutil.copytree(
                    code / part,
                    tmp_path / chapter / "01_main-chapter-code" / part,
                    ignore=skip,
                )
        shutil.copytree(
            ROOT / "worked_examples" / chapter,
            tmp_path / "worked_examples" / chapter,
            ignore=skip,
        )
    return tmp_path


def offline_env(**extra):
    env = dict(os.environ)
    env.update(GEMINI_API_KEY="", GEMINI_API_KEYS="")
    env.pop("MYCLAW_HOME", None)
    env.update(extra)
    return env


def run(clone, script, *args, env=None):
    return subprocess.run(
        [sys.executable, str(clone / "worked_examples" / script), *args],
        cwd=clone,
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env or offline_env(),
        timeout=60,
    )


def test_registry_demo_runs_offline(clone):
    result = run(clone, "ch02/registry_demo.py")
    assert result.returncode == 0, result.stderr
    assert "unknown tool 'delete_file'" in result.stdout
    assert "no such file: no_such_file.txt" in result.stdout


@pytest.mark.parametrize("script", API_SCRIPTS)
def test_api_scripts_start_and_ask_for_a_key(clone, script):
    result = run(clone, script)
    assert result.returncode != 0
    assert "No Gemini API key found" in result.stderr
    assert "ModuleNotFoundError" not in result.stderr


def test_setup_home_points_the_daily_log_at_its_own_home(clone):
    result = run(clone, "ch03/setup_home.py")
    assert result.returncode == 0, result.stderr
    workspace = clone / "worked_examples" / "ch03" / "home" / "workspace"
    agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    memory = (workspace / "memory").resolve().as_posix()
    assert f"Keep a daily log in {memory}/YYYY-MM-DD.md." in agents
    assert "~/.myclaw" not in agents
    source = clone / "ch03" / "01_main-chapter-code" / "workspace"
    for name in ("SOUL.md", "USER.md"):
        assert (workspace / name).read_text(encoding="utf-8") == (
            source / name
        ).read_text(encoding="utf-8")


def test_soul_b_in_the_script_matches_the_example_file():
    script = ROOT / "worked_examples" / "ch03" / "soul_contrast.py"
    tree = ast.parse(script.read_text(encoding="utf-8"))
    soul_b = next(
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "SOUL_B"
    )
    example = ROOT / "ch03" / "01_main-chapter-code" / "workspace"
    assert soul_b == (example / "SOUL_B.md").read_text(encoding="utf-8")


SOUL_DRIVER = '''\
import json
import sys

sys.path.insert(0, sys.argv[1])
import soul_contrast
from myclaw.providers import LLMProvider, LLMResponse, Usage

calls = []


class Recorder(LLMProvider):
    """Stands in for Gemini: records each request, replies "ok"."""

    model = "stub"

    def generate(self, messages, tools=None, system=None):
        calls.append(
            {"system": system, "tools": tools, "messages": len(messages)}
        )
        return LLMResponse(
            text="ok",
            tool_calls=[],
            message={"role": "assistant", "content": "ok"},
            usage=Usage(prompt=1, output=1, total=2),
            finish_reason="STOP",
            latency_s=0.0,
            model="stub",
        )


soul_contrast.GeminiProvider = Recorder
soul_contrast.main()
with open(sys.argv[2], "w", encoding="utf-8") as f:
    json.dump(calls, f)
'''


def test_soul_contrast_puts_the_daily_log_in_both_prompts(clone):
    driver = clone / "soul_driver.py"
    driver.write_text(SOUL_DRIVER, encoding="utf-8")
    scripts = clone / "worked_examples" / "ch03"
    example = clone / "ch03" / "01_main-chapter-code" / "workspace"
    soul_a = (example / "SOUL.md").read_text(encoding="utf-8")
    soul_b = (example / "SOUL_B.md").read_text(encoding="utf-8")
    day = time.strftime("%Y-%m-%d", time.localtime())
    for attempt in ("first", "second"):  # a re-run gets fresh sessions too
        out = clone / f"calls-{attempt}.json"
        result = subprocess.run(
            [sys.executable, str(driver), str(scripts), str(out)],
            cwd=clone,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=offline_env(),
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        calls = json.loads(out.read_text(encoding="utf-8"))
        assert len(calls) == 2, attempt
        for call in calls:
            assert f"## memory/{day}.md" in call["system"], attempt
            assert (
                "Upcoming (Saturday): Move the photo archive"
                in call["system"]
            ), attempt
            assert call["tools"] == [], attempt  # no tools registered
            assert call["messages"] == 1, attempt  # a fresh session
        assert soul_a in calls[0]["system"], attempt
        assert soul_b in calls[1]["system"], attempt
        assert soul_b not in calls[0]["system"], attempt
    home_soul = scripts / "home" / "workspace" / "SOUL.md"
    assert home_soul.read_text(encoding="utf-8") == soul_a


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_ws_client_connects_to_the_chapter_4_gateway(clone):
    code = clone / "ch04" / "01_main-chapter-code"
    port = free_port()
    token = secrets.token_hex(8)
    (code / "config.json").write_text(
        f'{{"host": "127.0.0.1", "port": {port}, "token": "{token}"}}',
        encoding="utf-8",
    )
    env = offline_env(
        GEMINI_API_KEY="placeholder-no-calls-are-made",
        MYCLAW_HOME=str(clone / "home"),
    )
    gateway = subprocess.Popen(
        [sys.executable, "-m", "myclaw.gateway", "config.json"],
        cwd=code,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 30
        while True:
            try:
                httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1)
                break
            except httpx.HTTPError:
                assert time.time() < deadline, "the gateway did not start"
                time.sleep(0.3)
        result = run(
            clone,
            "ch04/ws_client.py",
            "--url", f"ws://127.0.0.1:{port}/ws",
            "--token", token,
            "--wait", "2",
            env=env,
        )
    finally:
        gateway.terminate()
        gateway.wait(timeout=10)
    assert result.returncode == 0, result.stderr
    assert "client <- connect: ok session=" in result.stdout

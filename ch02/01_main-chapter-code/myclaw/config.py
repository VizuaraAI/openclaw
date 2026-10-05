"""Central configuration for MyClaw.

Model IDs drift; they are defined once here so that one edit
updates every listing in the book. IDs verified against the live
model list on 2026-08-16 (see research/ch02-notes.md).
"""

import os

from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "gemini-3.1-pro-preview"
CHEAP_MODEL = "gemini-3.7-flash"

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

SHELL = os.environ.get("MYCLAW_SHELL")


def load_gemini_keys() -> list[str]:
    """Return the configured Gemini API keys, in rotation order."""
    raw = os.environ.get("GEMINI_API_KEYS") or os.environ.get(
        "GEMINI_API_KEY"
    )
    if not raw:
        raise RuntimeError(
            "No Gemini API key found; set GEMINI_API_KEY in .env "
            "or the environment"
        )
    return [key.strip() for key in raw.split(",") if key.strip()]

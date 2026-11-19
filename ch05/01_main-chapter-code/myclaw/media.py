import secrets
import time

from myclaw import config
from myclaw.providers import MIME_TYPES, GeminiProvider, Usage

EXTENSIONS = {mime: ext for ext, mime in MIME_TYPES.items()}
TRANSCRIBE_PROMPT = (
    "Transcribe this voice note exactly. Reply with the transcript "
    "only."
)


def save_media(data: bytes, mime: str) -> str:
    """Store bytes under ~/.myclaw/media/; return the relative path."""
    folder = config.home() / "media"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{secrets.token_hex(3)}{EXTENSIONS[mime]}"
    (folder / name).write_bytes(data)
    return f"media/{name}"


def transcribe(rel: str, model: str) -> tuple[str, Usage, float]:
    """One model call: the audio goes in, the transcript comes out."""
    provider = GeminiProvider(model=model)
    response = provider.generate(
        [
            {
                "role": "user",
                "content": f"{TRANSCRIBE_PROMPT}\n[audio: {rel}]",
            }
        ]
    )
    return response.text.strip(), response.usage, response.latency_s

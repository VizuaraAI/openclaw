# Chapter 2 exercise solutions

This folder holds the code from the chapter's exercise solutions in appendix B of the book. The appendix explains each solution and where its code goes.

## Exercise 2.1: Make it less random

```python
payload = {
    "contents": [
        {"role": "user", "parts": [{"text": QUESTION}]}
    ],
    "generationConfig": {"temperature": 0},
}
```

## Exercise 2.2: Where does the time go?

This solution has no code. It is in appendix B.

## Exercise 2.3: Go local

```python
from myclaw.providers import OpenAICompatProvider

provider = OpenAICompatProvider(
    base_url="http://localhost:11434/v1",
    model="llama3.2",          # whatever `ollama list` shows
    api_key="unused",          # Ollama ignores it; the header
)                              # must still be present
```

## Exercise 2.4: A sixth tool

```python
def run_list_dir(path: str) -> dict:
    folder = Path(path).expanduser()
    if not folder.is_dir():
        return {"error": f"no such folder: {path}"}
    entries = [
        {"name": p.name, "bytes": p.stat().st_size}
        for p in sorted(folder.iterdir())[:200]
    ]
    return {"entries": entries}

registry.register(
    Tool(
        name="list_dir",
        description="List a folder's files and their sizes.",
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Folder to list.",
                }
            },
            "required": ["path"],
        },
        handler=run_list_dir,
    )
)
```

## Exercise 2.5: A third rail

```python
if self.max_seconds is not None:
    elapsed = time.perf_counter() - self._started
    if elapsed > self.max_seconds:
        return (
            f"wall-clock budget exceeded: "
            f"{elapsed:.0f}s > {self.max_seconds:.0f}s"
        )
```

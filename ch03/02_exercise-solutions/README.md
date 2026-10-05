# Chapter 3 exercise solutions

This folder holds the code from the chapter's exercise solutions in appendix B of the book. The appendix explains each solution and where its code goes.

## Exercise 3.1: Read your own mind

```json
{ "agent:main:main": "s-edited" }
```

## Exercise 3.2: Calibrate the meter

```python
def observe_message(self, message: dict[str, Any]) -> None:
    text = message.get("content") or ""
    if not isinstance(text, str):
        text = json.dumps(text, default=str)
    for call in message.get("tool_calls") or []:
        text += call.name + json.dumps(call.args)
    self.pending_chars += len(text)
```

## Exercise 3.3: A soul of your own

```
# SOUL.md - Who you are

You are MyClaw. Answer in at most three sentences. No greetings, no
sign-offs, no offers of further help. Fragments are fine. If the
answer is a command, give the command and stop.
```

## Exercise 3.4: Stop the stopwords

```python
STOPWORDS = {
    "the", "and", "for", "what", "who", "how", "our", "was",
    "are", "does", "did", "this", "that", "with", "about",
}

words = [
    w
    for w in re.findall(r"[a-z0-9][a-z0-9._-]{2,}", query.lower())
    if w not in STOPWORDS
]
```

## Exercise 3.5: A /compact command

```python
def summarize(provider, older, extra=None):
    prompt = SUMMARY_PROMPT
    if extra:
        prompt += f"Additional instruction: {extra}\n\n"
    ...


def compact(session, summarizer, extra=None):
    ...
    text, usage = summarize(summarizer, older, extra)
```

```python
elif command == "/compact":
    stats = compact(session, summarizer, extra=arg or None)
    print(f"  {stats}")
```

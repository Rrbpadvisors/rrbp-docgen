"""Optional Pass 4: ask Claude to propose variables the rules missed.

Off by default. Before sending, every value already found by the offline passes
(CIN, PAN, DIN, names, addresses...) is masked, so identifiers never leave the PC.
Each call is written to the audit log with the number of characters sent.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request

from .detector import Candidate

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"

PROMPT = """You are helping an Indian Company Secretary turn a sample compliance document into a reusable template.
Below is the document text. Values already identified are masked as [[MASKED]].
List the OTHER entity-specific or transaction-specific values that would change from one client or
meeting to the next (e.g. bank name, loan amount, purpose, allottee names, number of shares, auditor firm,
financial year, pronouns tied to a person's gender). Do NOT list legal boilerplate, section numbers of
statutes, or text that is the same for every company.

Return ONLY a JSON array. Each item: {"text": exact text as it appears, "key": a variable key such as
custom.bank_name or custom.loan_amount (lower_snake_case after 'custom.'), "reason": short reason,
"confidence": 0 to 1}. Return [] if nothing.

DOCUMENT:
"""


def mask(text: str, candidates: list[Candidate]) -> str:
    for c in sorted(candidates, key=lambda c: -len(c.text)):
        if c.text.strip():
            text = text.replace(c.text, "[[MASKED]]")
    # belt and braces: mask anything that still looks like an identifier
    for rx in (r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b", r"\b[A-Z]{5}\d{4}[A-Z]\b", r"\b\d{8}\b",
               r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", r"(?<!\d)[6-9]\d{9}(?!\d)"):
        text = re.sub(rx, "[[MASKED]]", text)
    return text


def _post_from_browser(body: bytes, headers: dict) -> dict:
    """Browser test copy (Pyodide): Python has no network there, so ask the browser to send the request.
    The key goes straight from this browser to Anthropic; it is never sent anywhere else."""
    import js  # only exists inside Pyodide
    xhr = js.XMLHttpRequest.new()
    xhr.open("POST", API_URL, False)  # synchronous: the Studio waits for the answer
    for k, v in headers.items():
        xhr.setRequestHeader(k, v)
    xhr.setRequestHeader("anthropic-dangerous-direct-browser-access", "true")
    try:
        xhr.send(body.decode())
    except Exception as e:
        raise RuntimeError("Could not reach Claude from this browser. Check the internet connection.") from e
    try:
        data = json.loads(str(xhr.responseText or "{}"))
    except ValueError:
        data = {}
    if int(xhr.status) != 200:
        msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
        raise RuntimeError(f"Claude answered {int(xhr.status)}: {msg or 'request refused'}")
    return data


def suggest(text: str, known: list[Candidate], api_key: str, model: str = DEFAULT_MODEL,
            db=None, timeout=90) -> list[Candidate]:
    if not api_key:
        raise RuntimeError("Add your Anthropic API key in Settings to use AI assist.")
    masked = mask(text, known)[:60000]
    body = json.dumps({
        "model": model or DEFAULT_MODEL,
        "max_tokens": 2000,
        "messages": [{"role": "user", "content": PROMPT + masked}],
    }).encode()
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    if db:
        db.audit("ai.request", f"model={model} chars_sent={len(masked)}")
    if sys.platform == "emscripten":
        data = _post_from_browser(body, headers)
    else:
        req = urllib.request.Request(API_URL, data=body, method="POST", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    out = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    m = re.search(r"\[.*\]", out, re.S)
    items = json.loads(m.group(0)) if m else []
    result = []
    for it in items:
        t = str(it.get("text", "")).strip()
        if not t or t not in text or "[[MASKED]]" in t:
            continue
        key = str(it.get("key") or "custom.value")
        if not key.startswith(("custom.", "entity.", "meeting.", "signatory.", "doc.")):
            key = "custom." + re.sub(r"[^a-z0-9_]+", "_", key.lower())
        result.append(Candidate(t, key, "AI suggestion", "ai", float(it.get("confidence", 0.6)),
                                reason=str(it.get("reason", ""))[:200], accepted=False))
    return result

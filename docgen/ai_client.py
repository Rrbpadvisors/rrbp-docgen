"""One place for every call to Claude (drafting, verification, reading documents, Template Studio).

- Key, model and on/off switch come from Settings, so a newer model is a settings change, not a code change.
- Every call is logged in the ai_usage table (tokens in/out) for the usage report in Settings.
- Works on the server (urllib, with retries) and in the browser test copy (the browser sends the request).
- Tests replace TRANSPORT with a fake, so nothing is sent during automated checks.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"
MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
# USD per million tokens (input, output) - used only for the estimate in Settings; editable there.
DEFAULT_PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (1.0, 5.0)}
DOC_TYPES = {".pdf": "application/pdf"}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
               ".gif": "image/gif"}
TRANSPORT = None  # tests: callable(body: dict, headers: dict) -> response dict


class AIError(RuntimeError):
    pass


# ------------------------------------------------------------------ settings
def enabled(db) -> bool:
    return db.get_setting("ai_enabled", "0") == "1" and bool(db.get_setting("ai_key", ""))


def client_data_allowed(db) -> bool:
    """Drafting from records and AI verification need client details to reach Claude."""
    return enabled(db) and db.get_setting("ai_client_data", "1") == "1"


def model(db) -> str:
    return db.get_setting("ai_model", DEFAULT_MODEL) or DEFAULT_MODEL


def require(db, client_data=False):
    if db.get_setting("ai_enabled", "0") != "1":
        raise AIError("AI is switched off. A partner can switch it on in Settings > AI assist.")
    if not db.get_setting("ai_key", ""):
        raise AIError("Add the Anthropic API key in Settings > AI assist.")
    if client_data and db.get_setting("ai_client_data", "1") != "1":
        raise AIError("Sending client details to Claude is switched off in Settings > AI assist.")


# ------------------------------------------------------------------ content helpers
def file_block(path: Path) -> dict:
    """A PDF or image as a content block Claude can read (scans included)."""
    ext = Path(path).suffix.lower()
    data = base64.b64encode(Path(path).read_bytes()).decode()
    if ext in DOC_TYPES:
        return {"type": "document", "source": {"type": "base64", "media_type": DOC_TYPES[ext], "data": data}}
    if ext in IMAGE_TYPES:
        return {"type": "image", "source": {"type": "base64", "media_type": IMAGE_TYPES[ext], "data": data}}
    raise AIError(f"Claude cannot read {ext} files directly.")


def readable(path: Path) -> bool:
    return Path(path).suffix.lower() in DOC_TYPES or Path(path).suffix.lower() in IMAGE_TYPES


def parse_json(text: str):
    """The first JSON object/array in Claude's answer (code fences and chatter tolerated)."""
    t = re.sub(r"```(?:json)?", "", text or "").strip()
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise AIError("Claude's answer did not contain the expected data. Please try again.")
    start = min(starts)
    dec = json.JSONDecoder()
    try:
        obj, _ = dec.raw_decode(t[start:])
        return obj
    except ValueError:
        end = max(t.rfind("}"), t.rfind("]"))
        try:
            return json.loads(t[start:end + 1])
        except ValueError:
            raise AIError("Claude's answer could not be read (incomplete data). Please try again.")


# ------------------------------------------------------------------ transport
def _post_server(body: dict, headers: dict, timeout=180) -> dict:
    data = json.dumps(body).encode()
    last = None
    for attempt in range(3):
        req = urllib.request.Request(API_URL, data=data, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            try:
                msg = (json.loads(e.read().decode()).get("error") or {}).get("message")
            except Exception:
                msg = None
            last = AIError(f"Claude answered {e.code}: {msg or e.reason}")
            if e.code in (429, 500, 502, 503, 529) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise last
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = AIError(f"Could not reach Claude ({getattr(e, 'reason', e)}). Check the internet connection.")
            if attempt < 2:
                time.sleep(2)
                continue
    raise last


def _post_browser(body: dict, headers: dict) -> dict:
    """Browser test copy (Pyodide): the browser sends the request straight to Anthropic."""
    import js  # only exists inside Pyodide
    last = None
    for attempt in range(2):
        xhr = js.XMLHttpRequest.new()
        xhr.open("POST", API_URL, False)
        for k, v in headers.items():
            xhr.setRequestHeader(k, v)
        xhr.setRequestHeader("anthropic-dangerous-direct-browser-access", "true")
        try:
            xhr.send(json.dumps(body))
        except Exception as e:
            raise AIError("Could not reach Claude from this browser. Check the internet connection.") from e
        try:
            data = json.loads(str(xhr.responseText or "{}"))
        except ValueError:
            data = {}
        status = int(xhr.status)
        if status == 200:
            return data
        msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
        last = AIError(f"Claude answered {status}: {msg or 'request refused'}")
        if status not in (429, 529, 500, 502, 503):
            break
    raise last


def call(db, purpose: str, content, system: str = "", max_tokens: int = 4000) -> str:
    """Send one request; returns Claude's text. `content` is a string or a list of content blocks."""
    require(db)
    m = model(db)
    # Only the parameters every Claude model accepts: newer models refuse sampling settings such as
    # temperature ("deprecated for this model"), so none are sent.
    body = {"model": m, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": content}]}
    if system:
        body["system"] = system
    headers = {"x-api-key": db.get_setting("ai_key", ""), "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    try:
        if TRANSPORT:
            data = TRANSPORT(body, headers)
        elif sys.platform == "emscripten":
            data = _post_browser(body, headers)
        else:
            data = _post_server(body, headers)
    except AIError as e:
        db.log_ai(purpose, m, ok=False, error=str(e))
        raise
    usage = data.get("usage") or {}
    db.log_ai(purpose, m, usage.get("input_tokens", 0), usage.get("output_tokens", 0))
    if data.get("stop_reason") == "max_tokens":
        db.audit("ai.truncated", purpose)
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def call_json(db, purpose: str, content, system: str = "", max_tokens: int = 4000):
    return parse_json(call(db, purpose, content, system, max_tokens))


def usage_report(db, since=None) -> dict:
    prices = dict(DEFAULT_PRICES)
    try:
        prices.update({k: tuple(v) for k, v in json.loads(db.get_setting("ai_prices", "{}") or "{}").items()})
    except ValueError:
        pass
    rows = db.ai_usage(since)
    total = 0.0
    for r in rows:
        pin, pout = prices.get(r["model"], (0, 0))
        r["cost_usd"] = round(((r["input_tokens"] or 0) * pin + (r["output_tokens"] or 0) * pout) / 1e6, 4)
        total += r["cost_usd"]
    return {"rows": rows, "total_usd": round(total, 4), "calls": sum(r["calls"] for r in rows)}


def guess_mime(path: Path) -> str:
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"

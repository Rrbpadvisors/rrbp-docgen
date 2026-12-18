"""Client-wise supporting records: store, read (text / scans via Claude) and extract facts for verification.

Facts are a small, uniform JSON per file:
  {"document_type", "entity_name", "cin", "llpin", "pan", "gstin", "address", "email",
   "people": [{"name", "din", "pan", "designation", "appointment_date", "cessation_date"}],
   "dates": [{"label", "date"}], "amounts": [{"label", "amount"}], "summary"}
They come from fixed rules first (no AI); Claude is used only for scans / photos, or when asked.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import mca

KINDS = ["MCA master data", "Incorporation documents (COI / MoA / AoA)", "KYC / ID proof", "Board / general resolution",
         "Minutes", "Statutory register", "Financial statements", "Letter / correspondence", "Agreement",
         "Regulatory approval / licence", "Other"]
ALLOWED = (".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".webp")
MAX_TEXT = 200_000

CIN_RX = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
LLPIN_RX = re.compile(r"\b[A-Z]{3}-\d{4}\b")
PAN_RX = re.compile(r"\b[A-Z]{3}[ABCFGHLJPTK][A-Z]\d{4}[A-Z]\b")
GSTIN_RX = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
DIN_RX = re.compile(r"(?:DIN|DPIN)\s*(?:No\.?|Number)?\s*[:\-]?\s*(\d{8})", re.I)
EMAIL_RX = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")


def read_text(path: Path) -> tuple[str, bool]:
    """(text, needs_ai) - needs_ai when the file is a scan or an image."""
    ext = path.suffix.lower()
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT], False
    if ext == ".docx":
        from .docxutil import doc_text, open_any
        return doc_text(open_any(path)[0])[:MAX_TEXT], False
    if ext == ".pdf":
        pages = mca.pdf_text(path)
        text = "\n".join(pages)
        per_page = len(re.sub(r"\s+", "", text)) / max(1, len(pages))
        return text[:MAX_TEXT], per_page < 40
    return "", True


def rule_facts(text: str) -> dict:
    facts = {"document_type": "", "cin": "", "llpin": "", "pan": "", "gstin": "", "email": "", "people": [],
             "dates": [], "amounts": []}
    if not text:
        return facts
    m = CIN_RX.search(text)
    if m:
        facts["cin"] = m.group(0)
    m = GSTIN_RX.search(text)
    if m:
        facts["gstin"] = m.group(0)
    pans = [p for p in PAN_RX.findall(text) if not facts["gstin"] or p not in facts["gstin"]]
    if pans:
        facts["pan"] = pans[0]
    m = EMAIL_RX.search(text)
    if m:
        facts["email"] = m.group(0).lower()
    for m in DIN_RX.finditer(text):
        before = text[max(0, m.start() - 120):m.start()]
        names = re.findall(r"((?:Mr\.?|Ms\.?|Mrs\.?|Shri|Smt\.?)?\s*[A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z.]+){1,4})\s*[,(]?\s*$",
                           before)
        facts["people"].append({"name": names[-1].strip() if names else "", "din": m.group(1)})
    return facts


def extract(db, fid: int, use_ai: bool | None = None) -> dict:
    """Read a stored client file and save its text + facts. use_ai None = only if the file needs it."""
    from . import ai_client
    row = db.client_file(fid)
    if not row:
        raise ValueError("File not found")
    path = db.data_file(row["file_path"])
    text, needs_ai = read_text(path)
    facts, note = rule_facts(text), ""
    if text and mca.is_mca_text(text) and path.suffix.lower() == ".pdf":
        parsed = mca.parse_text(mca.pdf_text(path))
        if parsed["fields"].get("cin") or parsed["fields"].get("llpin"):
            facts = mca.facts_from_parsed(parsed)
            note = "Read as MCA master data"
            if row["kind"] in (None, "", "Other", "Supporting document"):
                db.update_client_file(fid, kind="MCA master data")
    want_ai = needs_ai if use_ai is None else use_ai
    status = "Read" if text else "Needs AI reading"
    if want_ai:
        if not ai_client.client_data_allowed(db):
            status = "Needs AI reading" if needs_ai else status
            note = note or ("Scan / image: switch on AI in Settings to read it." if needs_ai else "")
        elif not ai_client.readable(path) and not text:
            note = "This file type cannot be read."
        else:
            ai = ai_read(db, path, text)
            facts = merge_facts(facts, ai)
            if needs_ai and ai.get("text"):
                text = ai["text"][:MAX_TEXT]
            status, note = "Read (AI)", note or "Read by Claude"
    db.update_client_file(fid, text_content=text, facts_json=json.dumps(facts), extract_status=status,
                          extract_note=note)
    return {"status": status, "note": note, "facts": facts, "text_len": len(text)}


AI_READ = """You are reading a document from an Indian company's compliance records (for a Company Secretary).
Return ONLY a JSON object with the facts printed in it:
{"document_type": "e.g. PAN card, Certificate of Incorporation, Board resolution, MCA master data, Aadhaar, letter",
 "entity_name": "", "cin": "", "llpin": "", "pan": "", "gstin": "", "address": "", "email": "",
 "people": [{"name": "", "din": "", "pan": "", "designation": "", "dob": "", "father_name": "", "address": ""}],
 "dates": [{"label": "what the date is", "date": "DD/MM/YYYY"}],
 "amounts": [{"label": "", "amount": ""}],
 "summary": "one sentence",
 "text": "the full readable text of the document if it is a scan or image, otherwise empty"}
Copy names, numbers and addresses exactly as printed. Use "" or [] when absent. For an Aadhaar card, give only the
last 4 digits of the Aadhaar number anywhere you mention it."""


def ai_read(db, path: Path, text: str = "") -> dict:
    from . import ai_client
    ai_client.require(db, client_data=True)
    if ai_client.readable(path):
        content = [ai_client.file_block(path), {"type": "text", "text": AI_READ}]
    else:
        content = AI_READ + "\n\nDOCUMENT TEXT:\n" + text[:60000]
    data = ai_client.call_json(db, "read-document", content, max_tokens=6000)
    return data if isinstance(data, dict) else {}


def merge_facts(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        if k == "text":
            continue
        if isinstance(v, list):
            seen = {json.dumps(x, sort_keys=True) for x in out.get(k) or []}
            out[k] = list(out.get(k) or []) + [x for x in v if json.dumps(x, sort_keys=True) not in seen]
        elif v and not out.get(k):
            out[k] = v
    return out


def client_facts(db, entity_id: int, limit_files=25) -> list[dict]:
    """Facts from this client's records, newest first, each tagged with its source file."""
    out = []
    for f in db.client_files(entity_id)[:limit_files]:
        try:
            facts = json.loads(f["facts_json"] or "{}")
        except ValueError:
            facts = {}
        if facts:
            out.append({"file_id": f["id"], "source": f"{f['title']} ({f['kind']}, {f['created_at'][:10]})",
                        "kind": f["kind"], "facts": facts})
    return out


def records_excerpt(db, entity_id: int, budget=40000) -> str:
    """Recent records' text for Claude (drafting context), within a character budget."""
    parts, used = [], 0
    for f in db.client_files(entity_id):
        row = db.client_file(f["id"])
        t = (row.get("text_content") or "").strip()
        if not t:
            continue
        chunk = t[: max(0, min(8000, budget - used))]
        if not chunk:
            break
        parts.append(f"--- {row['title']} ({row['kind']}, uploaded {row['created_at'][:10]}) ---\n{chunk}")
        used += len(chunk)
    return "\n\n".join(parts)

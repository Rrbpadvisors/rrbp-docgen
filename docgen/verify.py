"""Accuracy checks on a draft before approval.

Rules (always, no AI): blanks left, CIN/LLPIN, company name spelling, DIN <-> name pairs, PANs,
registered office, impossible / out-of-order dates, ceased officers, client master vs the latest MCA record.
Claude (if switched on): reads the draft against the client master and the client's supporting records and
reports anything else that does not match.
Each issue: {id, severity error|warning|info, code, message, found, expected, source}.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from datetime import date, datetime

from . import ai_client, records
from .docxutil import doc_text, open_any

CIN_RX = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
LLPIN_RX = re.compile(r"\b[A-Z]{3}-\d{4}\b")
PAN_RX = re.compile(r"\b[A-Z]{3}[ABCFGHLJPTK][A-Z]\d{4}[A-Z]\b")
DIN_RX = re.compile(r"(?:DIN|DPIN)\s*(?:No\.?|Number)?\s*[:\-]?\s*(\d{8})", re.I)
NAME_RX = re.compile(r"\b([A-Z][A-Za-z0-9&.,'()\- ]{2,90}?\b(?:PRIVATE\s+LIMITED|PVT\.?\s+LTD\.?|LIMITED|LLP))\b", re.I)
MONTHS = "january february march april may june july august september october november december".split()
DATE_RXS = [
    (re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(" + "|".join(MONTHS) + r"),?\s+(\d{4})\b", re.I), "dMy"),
    (re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I), "Mdy"),
]


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _nkey(s) -> str:
    s = _norm(s)
    s = re.sub(r"\bpvt\b", "private", s)
    s = re.sub(r"\bltd\b", "limited", s)
    return s


def _iid(code, *parts) -> str:
    return code + "-" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8]


def find_dates(text: str):
    out = []
    for rx, kind in DATE_RXS:
        for m in rx.finditer(text):
            g = m.groups()
            try:
                if kind == "dmy":
                    d = date(int(g[2]), int(g[1]), int(g[0]))
                elif kind == "ymd":
                    d = date(int(g[0]), int(g[1]), int(g[2]))
                elif kind == "dMy":
                    d = date(int(g[2]), MONTHS.index(g[1].lower()) + 1, int(g[0]))
                else:
                    d = date(int(g[2]), MONTHS.index(g[0].lower()) + 1, int(g[1]))
                out.append((m.group(0), d, None))
            except ValueError as e:
                out.append((m.group(0), None, str(e)))
    return out


def draft_text(db, d) -> str:
    rev = db.revision(d["id"])
    if not rev:
        return ""
    return doc_text(open_any(db.data_file(rev["docx_path"]))[0])


def rule_checks(db, d: dict, text: str) -> list[dict]:
    issues = []

    def add(sev, code, msg, found="", expected="", source="Client master", key=None):
        issues.append({"id": _iid(code, key if key is not None else (found, expected)), "severity": sev,
                       "code": code, "message": msg, "found": str(found or ""), "expected": str(expected or ""),
                       "source": source})

    up = text.upper()
    # 1. blanks / unfilled fields
    blanks = len(re.findall(r"_{5,}", text))
    if blanks:
        add("error", "blank", f"{blanks} blank(s) ________ still in the document - fill the missing values.",
            found=f"{blanks} blank(s)", key="blanks")
    for m in json.loads(d.get("missing_json") or "[]"):
        add("error", "missing", f"Missing value: {m.get('label') or m.get('key')}", key=m.get("key") or m.get("label"),
            source="Template")
    if "{{" in text or "{%" in text:
        add("error", "template", "Template code is left in the document ({{ ... }}).", key="tpl")
    e = db.entity(d["entity_id"]) if d.get("entity_id") else None
    if not e:
        add("warning", "client", "No client is linked to this draft, so client details could not be checked.",
            key="noclient")
        return issues
    # 2. CIN / LLPIN
    for found in sorted(set(CIN_RX.findall(up))):
        if e.get("cin") and found != e["cin"].upper():
            add("error", "cin", f"CIN {found} does not match the client's CIN.", found, e["cin"])
    for found in sorted(set(LLPIN_RX.findall(up))):
        if e.get("llpin") and found != e["llpin"].upper() and e.get("type", "").startswith("LLP"):
            add("error", "llpin", f"LLPIN {found} does not match the client's LLPIN.", found, e["llpin"])
    if e.get("cin") and "CIN" in up and e["cin"].upper() not in up:
        add("warning", "cin", "The document mentions a CIN but not the client's CIN.", "", e["cin"], key="cin-absent")
    # 3. company name spelling
    master = _nkey(e["name"])
    if master and master not in _nkey(text):
        near = []
        for m in NAME_RX.finditer(text):
            cand = m.group(1).strip()
            words = cand.split()
            for i in range(len(words)):
                sub = " ".join(words[i:])
                r = difflib.SequenceMatcher(None, _nkey(sub), master).ratio()
                if r > 0.8:
                    near.append((r, sub))
        if near:
            near.sort(reverse=True)
            add("error", "name", "Client name is spelt differently from the master.", near[0][1], e["name"])
        else:
            add("warning", "name", "The client's name (as in the master) does not appear in the document.", "",
                e["name"], key="name-absent")
    # 4. people: DIN <-> name, ceased officers, PAN
    people = db.entity_people(e["id"], active_only=False)
    active = [p for p in people if not p.get("cessation_date")]
    by_din = {(p.get("din") or "").strip(): p for p in people if p.get("din")}
    for m in DIN_RX.finditer(text):
        din = m.group(1)
        p = by_din.get(din)
        if not p:
            add("error", "din", f"DIN {din} does not belong to any director / partner of this client.", din,
                ", ".join(f"{x['name']} {x['din']}" for x in active if x.get("din")) or "-")
            continue
        if p.get("cessation_date"):
            add("error", "ceased", f"{p['name']} (DIN {din}) ceased on {p['cessation_date']}.", din, "", key=din)
        window = _norm(text[max(0, m.start() - 160):m.start()])
        # whose full name is written closest before this DIN?
        nearest, pos = None, -1
        for x in people:
            k = window.rfind(_norm(x["name"])) if _norm(x["name"]) else -1
            if k > pos:
                nearest, pos = x, k
        if nearest is not None and nearest["id"] != p["id"]:
            add("error", "din-name", f"DIN {din} belongs to {p['name']}, but it is written next to {nearest['name']}.",
                f"{nearest['name']} - DIN {din}", f"{p['name']} - DIN {din}")
        elif nearest is None:
            toks = [t for t in _norm(p["name"]).split() if len(t) > 2]
            if toks and sum(t in window for t in toks) < max(1, len(toks) - 1):
                add("warning", "din-name", f"DIN {din} belongs to {p['name']}, but that name is not next to it.",
                    din, p["name"])
    for p in people:
        if p.get("cessation_date") and _norm(p["name"]) and _norm(p["name"]) in _norm(text):
            add("warning", "ceased", f"{p['name']} is named in the document but ceased on {p['cessation_date']}.",
                p["name"], "", key=p["name"])
    known_pans = {(e.get("pan") or "").upper()} | {(p.get("pan") or "").upper() for p in people}
    for pan in sorted(set(PAN_RX.findall(up))):
        if pan not in known_pans and not (e.get("gstin") and pan in e["gstin"].upper()):
            add("warning", "pan", f"PAN {pan} is not the client's or an officer's PAN in the master.", pan, "")
    # 5. registered office
    ro = e.get("registered_office") or ""
    m = re.search(r"registered office\s+(?:situated\s+)?(?:at|is)\s*[:\-]?\s*(.{20,220})", text, re.I | re.S)
    if ro and m:
        seg = m.group(1)
        r = difflib.SequenceMatcher(None, _norm(seg[:len(ro) + 20]), _norm(ro)).ratio()
        if r < 0.75 and _norm(ro) not in _norm(text):
            add("warning", "address", "Registered office in the document differs from the master.",
                seg[:len(ro) + 10].strip(), ro)
    # 6. dates
    inc = e.get("incorporation_date")
    try:
        inc_d = datetime.strptime(inc[:10], "%Y-%m-%d").date() if inc else None
    except ValueError:
        inc_d = None
    today = date.today()
    for raw, dt, err in find_dates(text):
        if err:
            add("error", "date", f"'{raw}' is not a valid date ({err}).", raw, "")
        elif inc_d and dt < inc_d and dt.year > 1950:
            add("warning", "date", f"{raw} is before the date of incorporation ({inc}).", raw, inc)
        elif dt > date(today.year + 2, today.month, 1):
            add("warning", "date", f"{raw} is more than two years ahead - check it.", raw, "")
    vals = json.loads(d.get("values_json") or "{}")
    md, dd = vals.get("meeting.date"), vals.get("doc.date")
    if d.get("meeting_id") and not md:
        mrow = db.one("SELECT date FROM meetings WHERE id=?", (d["meeting_id"],))
        md = (mrow or {}).get("date")
    try:
        if md and dd and dd < md:
            add("warning", "date-order", f"Document date {dd} is before the meeting date {md}.", dd, md, "Values")
    except TypeError:
        pass
    # 7. master vs latest MCA record
    for f in records.client_facts(db, e["id"]):
        if f["kind"] != "MCA master data":
            continue
        fx = f["facts"]
        if fx.get("entity_name") and _nkey(fx["entity_name"]) != master:
            add("warning", "mca", "Client name in the master differs from the uploaded MCA record.",
                e["name"], fx["entity_name"], f["source"])
        if fx.get("address") and ro and difflib.SequenceMatcher(None, _norm(fx["address"]), _norm(ro)).ratio() < 0.85:
            add("warning", "mca", "Registered office in the master differs from the uploaded MCA record - upload "
                "it as an MCA update to refresh the master.", ro, fx["address"], f["source"])
        mca_dins = {p.get("din") for p in fx.get("people") or [] if p.get("din") and not p.get("cessation_date")}
        for p in active:
            if p.get("din") and mca_dins and p["din"] not in mca_dins and p["role"] in (
                    "Director", "Managing Director", "Whole-time Director", "Independent Director",
                    "Additional Director", "Nominee Director"):
                add("warning", "mca", f"{p['name']} (DIN {p['din']}) is active in the master but not in the MCA "
                    "record.", p["din"], "", f["source"], key=p["din"])
        break  # newest MCA record only
    return issues


AI_VERIFY = """You are checking a draft compliance document before a Company Secretary approves it.
Compare the DRAFT with the CLIENT MASTER and the SUPPORTING RECORDS. Report only real problems:
wrong or inconsistent names, DIN/PAN/CIN numbers, addresses, designations, dates, amounts (figures vs words),
numbering, internal contradictions, and facts that conflict with the records. Do not report style preferences.

CLIENT MASTER:
{master}

SUPPORTING RECORDS (facts extracted from the client's documents):
{facts}

DRAFT:
{draft}

Return ONLY a JSON array (empty if all is fine):
[{{"severity": "error|warning", "message": "what is wrong", "found": "text in draft", "expected": "correct value",
   "source": "which record shows it"}}]"""


def ai_checks(db, d: dict, text: str) -> list[dict]:
    from .drafting import client_brief
    master = client_brief(db, d.get("entity_id")) if d.get("entity_id") else {}
    facts = records.client_facts(db, d["entity_id"]) if d.get("entity_id") else []
    data = ai_client.call_json(db, "verify", AI_VERIFY.format(
        master=json.dumps(master, indent=1, default=str)[:20000],
        facts=json.dumps(facts, indent=1, default=str)[:30000], draft=text[:60000]), max_tokens=3000)
    out = []
    for it in data if isinstance(data, list) else []:
        msg = str(it.get("message") or "").strip()
        if not msg:
            continue
        sev = it.get("severity") if it.get("severity") in ("error", "warning") else "warning"
        out.append({"id": _iid("ai", msg[:80], it.get("found", "")), "severity": sev, "code": "ai",
                    "message": msg[:400], "found": str(it.get("found") or "")[:200],
                    "expected": str(it.get("expected") or "")[:200],
                    "source": "Claude: " + str(it.get("source") or "client records")[:100]})
    return out


def run(db, did: int, use_ai: bool | None = None) -> dict:
    d = db.draft(did)
    if not d:
        raise ValueError("Draft not found")
    text = draft_text(db, d)
    issues = rule_checks(db, d, text)
    ai_used, ai_error = False, ""
    want_ai = ai_client.client_data_allowed(db) if use_ai is None else use_ai
    if want_ai and text:
        try:
            seen = {(i["found"], i["code"]) for i in issues}
            issues += [i for i in ai_checks(db, d, text) if (i["found"], i["code"]) not in seen]
            ai_used = True
        except Exception as ex:
            ai_error = str(ex)
    # keep earlier overrides for issues that are still there
    try:
        old = {i["id"]: i.get("override") for i in json.loads(d.get("checks_json") or "{}").get("issues", [])}
    except ValueError:
        old = {}
    for i in issues:
        if old.get(i["id"]):
            i["override"] = old[i["id"]]
    order = {"error": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: order.get(i["severity"], 3))
    report = {"run_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "rev": d["current_rev"], "ai": ai_used,
              "ai_error": ai_error, "issues": issues,
              "errors": sum(1 for i in issues if i["severity"] == "error"),
              "warnings": sum(1 for i in issues if i["severity"] == "warning")}
    db.update_draft(did, checks_json=json.dumps(report), checks_at=report["run_at"])
    return report

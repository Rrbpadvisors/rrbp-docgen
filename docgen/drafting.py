"""The drafting assistant: an instruction in plain English -> a saved, formatted draft.

  create()     find the client, pick the template (Claude, or keyword match without AI), fill it from the
               client master + values Claude takes from the instruction and the client's records, render it on
               the letterhead and save it in the drafts library (revision 1). With no suitable template,
               Claude writes the document from scratch (mode 'ai').
  regenerate() / revise() / upload_revision()   every change is a new revision; nothing is lost.
  finalize()   after approval: final Word (+ PDF on the server) in the client's output folder and in History.
"""
from __future__ import annotations

import copy
import difflib
import json
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path

from . import ai_client, exporter, generator, paths, records, templater
from .db import DIRECTOR_ROLES
from .docxutil import resolve

SKIP_PREFIX = ("loop.", "firm.")
LIST_KEYS = ("directors", "people", "kmp", "partners")
STOP = set("the a an of for to and in on with by from at as is be this that please draft prepare make need "
           "create generate document client company private limited pvt ltd llp".split())

SYSTEM = ("You are the drafting assistant of RRBP Advisors, a firm of Indian Company Secretaries and Chartered "
          "Accountants (www.rrbp.in). You prepare compliance documents under Indian law (Companies Act 2013, "
          "LLP Act 2008, FEMA, SEZ and IFSCA regulations). Be precise; never invent facts such as names, DINs, "
          "amounts or dates that are not given - leave them out and list them as missing instead.")


# ------------------------------------------------------------------ client & template choice
def _core(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]+", " ", (name or "").lower())
    n = re.sub(r"\b(private|pvt|limited|ltd|llp|the|company|co|ifsc|india)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def find_entity(db, text: str) -> dict | None:
    t = text or ""
    m = re.search(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b|\b[A-Z]{3}-\d{4}\b", t.upper())
    if m:
        e = db.entity_by_id_no(m.group(0), m.group(0))
        if e:
            return e
    low = " " + re.sub(r"[^a-z0-9 ]+", " ", t.lower()) + " "
    low = re.sub(r"\s+", " ", low)
    best, best_len = None, 0
    for e in db.entities():
        for cand in (e.get("short_name"), e.get("name")):
            core = _core(cand or "")
            if len(core) >= 3 and f" {core} " in low and len(core) > best_len:
                best, best_len = e, len(core)
    return best


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in STOP and len(w) > 2}


def rank_templates(db, text: str, limit=12) -> list[tuple[float, dict]]:
    words = _words(text)
    out = []
    for t in db.templates(status="Approved"):
        title = _words(t["title"])
        other = _words(" ".join(str(t.get(k) or "") for k in ("tags", "category", "doc_type", "law_ref")))
        score = 3 * len(words & title) + len(words & other)
        for w in words:
            for tw in title:
                if w != tw and len(w) > 4 and (w.startswith(tw[:5]) or tw.startswith(w[:5])):
                    score += 1
        out.append((score, t))
    out.sort(key=lambda x: (-x[0], x[1]["title"]))
    return out[:limit]


def template_fields(db, template_id: int) -> list[dict]:
    t = db.template(template_id)
    out, seen = [], set()
    for v in templater.find_variables(resolve(t["file_path"])):
        if v.key in seen or v.key.startswith(SKIP_PREFIX) or "[]" in v.key or v.key.split("[")[0] in LIST_KEYS:
            continue
        seen.add(v.key)
        out.append({"key": v.key, "label": v.label, "group": v.group, "filters": v.filters})
    return out


def _is_date_key(k: str, filters=()) -> bool:
    return k.endswith("date") or k.endswith("_date") or any("date" in f for f in filters)


# ------------------------------------------------------------------ client facts for Claude
def client_brief(db, entity_id) -> dict:
    if not entity_id:
        return {}
    e = db.entity(entity_id) or {}
    keep = ("name", "short_name", "type", "cin", "llpin", "pan", "gstin", "registered_office", "email",
            "incorporation_date", "authorised_capital", "paid_up_capital", "roc", "ifsca_reg_no")
    people = [{"name": p["name"], "role": p["role"], "designation": p.get("designation"), "din": p.get("din"),
               "pan": p.get("pan"), "appointed": p.get("appointment_date")} for p in db.entity_people(entity_id)]
    meetings = [{"id": m["id"], "type": m["type"], "number": m["number"], "date": m["date"], "time": m["time"],
                 "venue": m["venue"]} for m in db.meetings(entity_id)[:6]]
    return {"client": {k: e.get(k) for k in keep if e.get(k)}, "people": people, "recent_meetings": meetings}


# ------------------------------------------------------------------ planning
PLAN_PROMPT = """Today is {today}. A team member of RRBP Advisors asked:

INSTRUCTION:
{instruction}

{client_part}
APPROVED TEMPLATES (choose the one that fits the instruction; use null if none fits):
{templates}

Return ONLY a JSON object:
{{"template_id": <id or null>,
  "reason": "why this template (one line)",
  "title": "a short title for this document, e.g. 'Board resolution - opening of bank account with HDFC Bank'",
  "values": {{"<field key from that template>": "<value>"}},
  "meeting_id": <id of one of the client's recent meetings if the instruction refers to it, else null>,
  "signatory_name": "<name of the person who should sign, if stated or obvious, else empty>",
  "missing": ["<field keys you could not determine>"],
  "notes": ["<anything the reviewer must check>"]}}
Rules: fill only keys listed for the chosen template. Each value is inserted where {{{{ key }}}} appears in
the template's "text" - read the words around it so nothing is repeated (e.g. if the text already says
"{{{{ custom.bank_branch }}}} Branch", give "GIFT City", not "GIFT City Branch"). Dates as YYYY-MM-DD. Amounts in figures as written
(e.g. 50,00,000). Take values only from the instruction, the client data and the client's records - never invent.
Fields starting with entity., signatory., person and directors are filled automatically from the client master:
do not fill them unless the instruction gives a different value on purpose."""

FREE_PROMPT = """Today is {today}. Draft the following document for a client of RRBP Advisors.

INSTRUCTION:
{instruction}

{client_part}
Write a complete, professionally worded document as an Indian Company Secretary would, ready for the
client's letterhead. Use the client's exact name, CIN and registered office from the data above. Where a
fact is needed but not given (e.g. a date, amount, bank name), write ________ in its place and list it under
"missing".

Return ONLY a JSON object:
{{"title": "short document title",
  "blocks": [{{"type": "title|heading|paragraph|numbered|bullet|resolution|signature|address|date_place|spacer",
              "text": "the text (for signature: lines separated by \\n)"}}],
  "missing": ["what is still needed"],
  "notes": ["anything the reviewer must check"]}}"""


def _client_part(db, entity_id, with_records=True) -> str:
    if not entity_id:
        return "CLIENT: not identified.\n"
    if not ai_client.client_data_allowed(db):
        e = db.entity(entity_id)
        return f"CLIENT: {e['name']} (details are filled from the client master automatically).\n"
    part = "CLIENT DATA (from the client master):\n" + json.dumps(client_brief(db, entity_id), indent=1, default=str)
    if with_records:
        ex = records.records_excerpt(db, entity_id, 30000)
        if ex:
            part += "\n\nCLIENT'S RECORDS (excerpts of uploaded supporting documents):\n" + ex
    return part + "\n"


def plan(db, instruction: str, entity_id=None, template_id=None) -> dict:
    """Decide template + values. Without AI: best keyword match, values left for the user."""
    ranked = rank_templates(db, instruction, 15)
    if template_id:
        t = db.template(int(template_id))
        if not t or t["status"] != "Approved":
            raise ValueError("Choose an approved template.")
        ranked = [(99, t)] + [r for r in ranked if r[1]["id"] != t["id"]]
    if not ai_client.enabled(db):
        if not ranked or (ranked[0][0] <= 0 and not template_id):
            raise ValueError("No template matches the instruction. Pick a template, or switch on AI in Settings so "
                             "Claude can choose one or draft from scratch.")
        t = ranked[0][1]
        return {"template_id": t["id"], "title": t["title"], "values": {}, "missing": [], "notes": [
            "AI is off: template chosen by keyword match; fill the remaining fields below."], "mode": "template",
                "reason": "keyword match"}
    cands = [r[1] for r in ranked] if ranked else []
    tlist = []
    for i, t in enumerate(cands[:15]):
        keys = [f["key"] for f in template_fields(db, t["id"])]
        item = {"id": t["id"], "title": t["title"], "category": t["category"], "doc_type": t["doc_type"],
                "fields": keys}
        if i < 5 and t.get("body_text"):
            # the wording around each field, so values are not repeated ("GIFT City Branch Branch")
            item["text"] = re.sub(r"\s+", " ", t["body_text"])[:1500]
        tlist.append(item)
    prompt = PLAN_PROMPT.format(today=date.today().isoformat(), instruction=instruction.strip(),
                                client_part=_client_part(db, entity_id), templates=json.dumps(tlist, indent=1))
    p = ai_client.call_json(db, "draft-plan", prompt, SYSTEM, max_tokens=3000)
    if not isinstance(p, dict):
        p = {}
    tid = p.get("template_id")
    if template_id:
        tid = int(template_id)
    valid = {t["id"] for t in cands}
    if tid is not None:
        try:
            tid = int(tid)
        except (TypeError, ValueError):
            tid = None
    if tid not in valid:
        tid = None
    p["template_id"] = tid
    p["mode"] = "template" if tid else "ai"
    if tid:
        keys = {f["key"] for f in template_fields(db, tid)}
        auto = ("entity.", "signatory.", "person", "directors", "firm.")
        p["values"] = {k: str(v) for k, v in (p.get("values") or {}).items()
                       if k in keys and v not in (None, "") and not k.startswith(auto)}
    return p


# ------------------------------------------------------------------ context / missing
def _signatory(db, entity_id, name) -> int | None:
    if not (entity_id and name):
        return None
    best, score = None, 0.0
    for p in db.entity_people(entity_id):
        r = difflib.SequenceMatcher(None, p["name"].lower(), name.lower()).ratio()
        if r > score:
            best, score = p, r
    return best["link_id"] if best and score > 0.8 else None


def build_ctx(db, d: dict, values: dict) -> dict:
    return templater.build_context(db, d.get("entity_id"), d.get("meeting_id"), d.get("signatory_link_id"), values)


def missing_fields(db, template_id, ctx) -> list[dict]:
    out = []
    for f in template_fields(db, template_id):
        if f["key"].startswith("person") and not re.match(r"person\d+\.", f["key"]):
            continue
        v = templater.get_path(ctx, f["key"])
        if v in (None, ""):
            out.append({"key": f["key"], "label": f["label"]})
    return out


# ------------------------------------------------------------------ free-form (AI) documents
def _safe(text: str) -> str:
    return (text or "").replace("{{", "{ {").replace("}}", "} }").replace("{%", "{ %").replace("%}", "% }")


def build_body_docx(blocks: list[dict], out: Path) -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Times New Roman"
    st.font.size = Pt(12)
    st.paragraph_format.space_after = Pt(6)
    n = 0
    for b in blocks or []:
        kind = (b.get("type") or "paragraph").lower()
        text = _safe(str(b.get("text") or ""))
        if kind == "spacer":
            doc.add_paragraph("")
            continue
        if kind == "signature" or kind == "address":
            for i, line in enumerate(text.split("\n")):
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(0)
                r = p.add_run(line)
                if kind == "signature" and i == 0:
                    r.bold = True
            doc.add_paragraph("")
            continue
        p = doc.add_paragraph()
        if kind == "title":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(text.upper())
            r.bold = True
            r.underline = True
            continue
        if kind == "heading":
            r = p.add_run(text)
            r.bold = True
            continue
        if kind == "numbered":
            n += 1
            text = f"{n}. {text}"
        elif kind == "bullet":
            text = "\u2022 " + text
        if kind == "date_place":
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        m = re.match(r"^(RESOLVED (?:FURTHER )?THAT|FURTHER RESOLVED THAT)(.*)$", text, re.S)
        if m:
            r = p.add_run(m.group(1))
            r.bold = True
            p.add_run(m.group(2))
        else:
            p.add_run(text)
    doc.save(str(out))
    return out


def blocks_from_text(text: str) -> list[dict]:
    return [{"type": "paragraph", "text": para.strip()} for para in re.split(r"\n\s*\n|\n", text or "") if para.strip()]


# ------------------------------------------------------------------ rendering a revision
def render(db, did: int, source: str, note: str = "") -> dict:
    """Render the draft's current values/body to a new revision. Returns warnings + missing."""
    d = db.draft(did)
    values = json.loads(d.get("values_json") or "{}")
    warnings, missing = [], []
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "draft.docx"
        if d["mode"] == "template" and d.get("template_id"):
            ctx = build_ctx(db, d, values)
            _, warnings = generator.render_docx(db, d["template_id"], ctx, d.get("layout") or "letterhead",
                                                d.get("entity_id"), out)
            missing = missing_fields(db, d["template_id"], ctx)
        else:
            body = json.loads(d.get("body_json") or "{}")
            raw = Path(td) / "body.docx"
            build_body_docx(body.get("blocks") or [], raw)
            _, warnings = generator.apply_layout_to(db, raw, d.get("layout") or "letterhead", d.get("entity_id"), out)
            missing = [{"key": "", "label": m} for m in body.get("missing") or []]
        rev = db.add_revision(did, out, source, note, d.get("values_json"))
    db.update_draft(did, missing_json=json.dumps(missing), checks_json=None, checks_at=None,
                    status="Draft" if d["status"] == "Approved" else d["status"])
    return {"rev": rev, "warnings": warnings, "missing": missing}


# ------------------------------------------------------------------ public API
def create(db, instruction: str, entity_id=None, template_id=None, layout_mode="letterhead",
           file_ids=None) -> dict:
    instruction = (instruction or "").strip()
    if len(instruction) < 5:
        raise ValueError("Describe the document you need, e.g. 'Board resolution for opening a bank account "
                         "with HDFC Bank, GIFT City branch for Sunrise Demo Trading'.")
    if not entity_id:
        e = find_entity(db, instruction)
        entity_id = e["id"] if e else None
    if file_ids and entity_id:
        for fid in file_ids:
            try:
                records.extract(db, int(fid))
            except Exception as ex:  # a bad attachment must not stop the draft
                db.audit("records.extract_failed", f"{fid}: {ex}")
    p = plan(db, instruction, entity_id, template_id)
    notes = list(p.get("notes") or [])
    sig = p.get("signatory_name") or ""
    if entity_id and sig and not _signatory(db, entity_id, sig):
        gone = [x for x in db.entity_people(entity_id, active_only=False) if x.get("cessation_date") and
                difflib.SequenceMatcher(None, x["name"].lower(), sig.lower()).ratio() > 0.8]
        notes.insert(0, f"{gone[0]['name']} ceased on {gone[0]['cessation_date']} and cannot sign - choose another "
                        "signatory." if gone else f"'{sig}' is not an officer of this client in the master - "
                                                    "choose the signatory.")
    if not entity_id:
        notes.insert(0, "No client was identified - client details are blank. Choose the client and regenerate.")
    if p["mode"] == "template":
        t = db.template(p["template_id"])
        values = dict(p.get("values") or {})
        meeting_id = p.get("meeting_id") if entity_id else None
        if meeting_id and not db.one("SELECT 1 FROM meetings WHERE id=? AND entity_id=?", (meeting_id, entity_id)):
            meeting_id = None
        did = db.create_draft(entity_id=entity_id, template_id=t["id"], template_version=t["current_version"],
                              title=(p.get("title") or t["title"])[:200], instruction=instruction, mode="template",
                              meeting_id=meeting_id, signatory_link_id=_signatory(db, entity_id, p.get("signatory_name")),
                              layout=layout_mode, values_json=json.dumps(values),
                              notes=json.dumps({"plan": p.get("reason", ""), "notes": notes}))
    else:
        ai_client.require(db)
        prompt = FREE_PROMPT.format(today=date.today().isoformat(), instruction=instruction,
                                    client_part=_client_part(db, entity_id))
        body = ai_client.call_json(db, "draft-write", prompt, SYSTEM, max_tokens=8000)
        if not isinstance(body, dict) or not body.get("blocks"):
            raise ValueError("Claude could not draft this document. Try rephrasing the instruction.")
        notes = notes + list(body.get("notes") or []) + ["No template matched - written by Claude from scratch. "
                                                         "Review the wording carefully."]
        did = db.create_draft(entity_id=entity_id, title=(body.get("title") or instruction[:80])[:200],
                              instruction=instruction, mode="ai", layout=layout_mode,
                              body_json=json.dumps({"blocks": body["blocks"], "missing": body.get("missing") or []}),
                              values_json="{}", notes=json.dumps({"plan": "free drafting", "notes": notes}))
    r = render(db, did, "assistant", "First draft")
    return {"draft_id": did, **r, "notes": notes}


def update_values(db, did: int, values: dict | None = None, **meta) -> dict:
    d = db.draft(did)
    if not d:
        raise ValueError("Draft not found")
    if d["status"] == "Approved":
        raise ValueError("This draft is approved. Reopen it first to make changes.")
    upd = {k: meta[k] for k in ("title", "layout", "meeting_id", "signatory_link_id", "entity_id") if k in meta}
    if values is not None:
        cur = json.loads(d.get("values_json") or "{}")
        cur.update({k: v for k, v in values.items() if isinstance(k, str)})
        upd["values_json"] = json.dumps({k: v for k, v in cur.items() if v not in (None,)})
    db.update_draft(did, **upd)
    return render(db, did, "edit", meta.get("note") or "Values updated")


REVISE_TEMPLATE = """This draft was made from a template. Current field values:
{values}

Field keys available: {keys}

Requested change: {instruction}

Return ONLY JSON: {{"values": {{"<key>": "<new value>"}}, "needs_wording_change": true|false,
"note": "what you changed"}}.
Set needs_wording_change true only if the change cannot be done by changing field values (it needs different
wording of the fixed text)."""

REVISE_FREE = """Current document (JSON blocks):
{blocks}

{client_part}
Requested change: {instruction}

Return ONLY the full revised document as JSON:
{{"title": "", "blocks": [...same format...], "missing": [...], "note": "what you changed"}}"""


def revise(db, did: int, instruction: str) -> dict:
    d = db.draft(did)
    if not d:
        raise ValueError("Draft not found")
    if d["status"] == "Approved":
        raise ValueError("This draft is approved. Reopen it first to make changes.")
    ai_client.require(db)
    if d["mode"] == "template":
        values = json.loads(d.get("values_json") or "{}")
        keys = [f["key"] for f in template_fields(db, d["template_id"])]
        r = ai_client.call_json(db, "draft-revise", REVISE_TEMPLATE.format(
            values=json.dumps(values, indent=1), keys=", ".join(keys), instruction=instruction), SYSTEM, 2000)
        if isinstance(r, dict) and not r.get("needs_wording_change"):
            new = {k: str(v) for k, v in (r.get("values") or {}).items() if k in keys}
            values.update(new)
            db.update_draft(did, values_json=json.dumps(values))
            out = render(db, did, "ai-edit", (r.get("note") or instruction)[:300])
            out["note"] = r.get("note", "")
            return out
        # wording change: convert to an editable AI draft built from the current text
        from .docxutil import doc_text, open_any
        cur = db.revision(did)
        text = doc_text(open_any(db.data_file(cur["docx_path"]))[0])
        blocks = blocks_from_text(text)
        db.update_draft(did, mode="ai", body_json=json.dumps({"blocks": blocks, "missing": []}))
        d = db.draft(did)
    body = json.loads(d.get("body_json") or "{}")
    r = ai_client.call_json(db, "draft-revise", REVISE_FREE.format(
        blocks=json.dumps(body.get("blocks") or [], indent=0), client_part=_client_part(db, d.get("entity_id"), False),
        instruction=instruction), SYSTEM, 8000)
    if not isinstance(r, dict) or not r.get("blocks"):
        raise ValueError("Claude could not apply that change. Try rephrasing it.")
    db.update_draft(did, body_json=json.dumps({"blocks": r["blocks"], "missing": r.get("missing") or []}),
                    title=(r.get("title") or d["title"])[:200])
    out = render(db, did, "ai-edit", (r.get("note") or instruction)[:300])
    out["note"] = r.get("note", "")
    return out


def upload_revision(db, did: int, path: Path, note="") -> int:
    d = db.draft(did)
    if not d:
        raise ValueError("Draft not found")
    if d["status"] == "Approved":
        raise ValueError("This draft is approved. Reopen it first to make changes.")
    rev = db.add_revision(did, path, "upload", note or "Edited Word file uploaded")
    db.update_draft(did, checks_json=None, checks_at=None, missing_json="[]")
    return rev


def restore_revision(db, did: int, rev: int) -> int:
    r = db.revision(did, rev)
    if not r:
        raise ValueError("Revision not found")
    return db.add_revision(did, db.data_file(r["docx_path"]), "restore", f"Restored revision {rev}", r["values_json"])


def finalize(db, did: int, overrides: dict | None = None, out_root: Path | None = None) -> dict:
    """Approve: block on unresolved errors, then file the final Word (+ PDF) and log it in History."""
    from . import verify
    d = db.draft(did)
    if not d:
        raise ValueError("Draft not found")
    if d["status"] == "Approved":
        raise ValueError("Already approved.")
    try:
        report = json.loads(d.get("checks_json") or "{}")
    except ValueError:
        report = {}
    if report.get("rev") != d["current_rev"]:
        report = verify.run(db, did)          # checks are re-run only if the document changed since
    overrides = {str(k): str(v).strip() for k, v in (overrides or {}).items() if str(v).strip()}
    open_errors = [i for i in report["issues"] if i["severity"] == "error" and i["id"] not in overrides]
    if open_errors:
        raise ValueError(f"{len(open_errors)} error(s) must be fixed or explained before approval: "
                         + "; ".join(i["message"] for i in open_errors[:3]))
    for i in report["issues"]:
        if i["id"] in overrides:
            i["override"] = overrides[i["id"]]
    from .db import current_user, now
    report["approved_with_overrides"] = len(overrides)
    db.update_draft(did, checks_json=json.dumps(report))
    cur = db.revision(did)
    src = db.data_file(cur["docx_path"])
    ent = db.entity(d["entity_id"]) if d.get("entity_id") else {}
    t = db.template(d["template_id"]) if d.get("template_id") else {}
    root = Path(out_root or db.get_setting("output_dir") or paths.default_output_dir())
    from .formatters import fy
    folder = root / generator.safe_name((ent or {}).get("short_name") or (ent or {}).get("name") or "General") / \
        f"FY {fy(date.today().isoformat())}" / generator.safe_name((t or {}).get("category") or "Drafts")
    folder.mkdir(parents=True, exist_ok=True)
    stem = generator.safe_name(f"{date.today().isoformat()}_{(ent or {}).get('short_name') or (ent or {}).get('name') or ''}_{d['title']}")
    final_docx = generator.unique(folder / f"{stem}.docx")
    shutil.copy2(src, final_docx)
    pdf, warnings = None, []
    try:
        pdf = generator.unique(folder / f"{stem}.pdf")
        exporter.to_pdf(final_docx, pdf, False, db.get_setting("pdf_engine", "auto"))
    except Exception as e:
        pdf = None
        warnings.append(str(e))
    gid = db.log_generation(template_id=d.get("template_id"), version_no=d.get("template_version"),
                            entity_id=d.get("entity_id"), title=d["title"], values_json=d.get("values_json") or "{}",
                            layout=d.get("layout"), docx_path=str(final_docx), pdf_path=str(pdf or ""),
                            sha256=exporter.sha256(pdf) if pdf else exporter.sha256(final_docx))
    db.update_draft(did, status="Approved", approved_by=current_user(), approved_at=now(), final_docx=str(final_docx),
                    final_pdf=str(pdf or ""), generated_id=gid)
    db.audit("draft.approve", f"{did}: {d['title']} (r{d['current_rev']}, {len(overrides)} override(s))")
    return {"docx": final_docx, "pdf": pdf, "warnings": warnings, "generated_id": gid}


def reopen(db, did: int):
    d = db.draft(did)
    if not d or d["status"] != "Approved":
        raise ValueError("Only an approved draft can be reopened.")
    db.update_draft(did, status="Draft", approved_by=None, approved_at=None)
    db.audit("draft.reopen", str(did))

"""MCA 'View Company / LLP Master Data' (saved as PDF) -> client master, with review-and-approve updates.

Flow
  1. parse_pdf()       reads the PDF text (layout preserved) into company fields + directors/signatories.
                       If the PDF is a scan (no text), parse_with_ai() asks Claude to read it (same output).
  2. propose()         compares it with the client master and stores a *pending* import with every change listed.
  3. apply_import()    after a partner approves (all or selected changes, optionally edited), writes it -
                       in one transaction - and files the PDF in the client's records.
Nothing reaches the client master until step 3.
"""
from __future__ import annotations

import difflib
import json
import re
from datetime import datetime
from pathlib import Path

from .db import DIRECTOR_ROLES, ENTITY_FIELDS, ROLES

# label prefix (lower case) -> entity field
LABELS = [
    ("cin", "cin"), ("llpin", "llpin"), ("company name", "name"), ("llp name", "name"), ("name of llp", "name"),
    ("roc name", "roc"), ("registration number", "roc_registration_no"),
    ("date of incorporation", "incorporation_date"), ("email id", "email"), ("email", "email"),
    ("registered address", "registered_office"), ("address of registered office", "registered_office"),
    ("address at which the books", "books_address"), ("listed in stock exchange", "listed"),
    ("category of company", "company_category"), ("subcategory of the company", "company_subcategory"),
    ("class of company", "company_class"), ("authorised capital", "authorised_capital"),
    ("paid up capital", "paid_up_capital"), ("total obligation of contribution", "paid_up_capital"),
    ("date of last agm", "last_agm_date"), ("date of balance sheet", "balance_sheet_date"),
    ("company status", "company_status"), ("llp status", "company_status"), ("small company", "small_company"),
    ("rd (name and region)", "rd"), ("roc (name and office)", "roc"),
]
LABELS.sort(key=lambda x: -len(x[0]))
DATE_FIELDS = {"incorporation_date", "last_agm_date", "balance_sheet_date"}
FIELD_LABELS = dict(ENTITY_FIELDS) | {
    "roc_registration_no": "ROC registration no.", "company_category": "Category of company",
    "company_subcategory": "Sub-category", "company_class": "Class of company", "listed": "Listed",
    "company_status": "Status (MCA)", "small_company": "Small company", "rd": "Regional Director",
    "last_agm_date": "Date of last AGM", "balance_sheet_date": "Date of last balance sheet",
    "books_address": "Books of account kept at", "type": "Entity type"}
SECTION_STOP = ("index of charges", "director/signatory details", "directors/signatory details",
                "director/designated partner details", "designated partner")
CIN_RX = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
LLPIN_RX = re.compile(r"\b[A-Z]{3}-\d{4}\b")
PAN_RX = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


# ------------------------------------------------------------------ helpers
def _segments(line: str):
    """[(start_col, text)] for pieces separated by 2+ spaces."""
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def iso_date(v: str) -> str:
    v = (v or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(v, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return v


def clean_value(field: str, v: str) -> str:
    v = re.sub(r"\s+", " ", (v or "")).strip()
    if v in ("-", "--", "NA", "N/A"):
        return ""
    if field == "email":
        v = v.replace("[at]", "@").replace("[dot]", ".").replace(" ", "").lower()
    if field in DATE_FIELDS:
        v = iso_date(v)
    if field in ("cin", "llpin"):
        v = v.upper().replace(" ", "")
    return v


def norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def pdf_text(path: Path) -> list[str]:
    from pypdf import PdfReader
    r = PdfReader(str(path))
    out = []
    for p in r.pages:
        try:
            out.append(p.extract_text(extraction_mode="layout") or "")
        except Exception:
            out.append(p.extract_text() or "")
    return out


def is_mca_text(text: str) -> bool:
    t = text.lower()
    return "ministry of corporate affairs" in t and ("company information" in t or "llp information" in t
                                                      or "company name" in t or "llp name" in t)


# ------------------------------------------------------------------ parsing
def parse_text(pages: list[str]) -> dict:
    fields, people, charges, notes = {}, [], [], []
    section = None
    cur = None
    valcol = None
    header = None          # [(center, name)] of the directors table
    block: list[str] = []

    def flush_block():
        nonlocal block
        if header and block:
            people.extend(_rows_from_block(block, header))
        block = []

    for page in pages:
        for raw in page.splitlines():
            line = raw.rstrip()
            low = line.strip().lower()
            if not low:
                if section == "people":
                    flush_block()
                continue
            if low.startswith(("company information", "llp information")):
                section, cur = "company", None
                continue
            if low.startswith("index of charges"):
                flush_block()
                section, cur = "charges", None
                continue
            if "signatory details" in low or "designated partner details" in low or low.startswith("director details"):
                flush_block()
                section, header = "people", None
                continue
            if re.match(r"^\d{2}/\d{2}/\d{4},\s*\d{1,2}:\d{2}", low) or "mca services" in low and len(low) < 120:
                continue  # browser print header
            if section == "company":
                segs = _segments(line)
                if valcol is None and low.startswith(("cin", "llpin")) and len(segs) >= 2:
                    valcol = segs[1][0]
                vc = valcol or 40
                label = " ".join(t for c, t in segs if c < vc - 3).strip()
                value = " ".join(t for c, t in segs if c >= vc - 3).strip()
                if label:
                    key = next((f for lab, f in LABELS if label.lower().startswith(lab)), None)
                    if key:
                        cur = key
                        if key not in fields or not fields[key]:
                            fields[key] = value
                        continue
                    if not value:
                        if cur and label.lower() in ("maintained",):
                            continue
                        cur = None           # a sub-heading such as "Jurisdiction"
                        continue
                    cur = None
                    continue
                if value and cur:
                    fields[cur] = (fields.get(cur, "") + " " + value).strip()
            elif section == "charges":
                if "no records found" in low:
                    continue
                charges.append(line.strip())
            elif section == "people":
                if ("din" in low and "name" in low) or (header is None and "designation" in low):
                    header = [((c + len(t) / 2), t.lower()) for c, t in _segments(line)]
                    continue
                if header is not None and re.fullmatch(r"(no\.?|appointment|date|no\.?\s+appointment\s+date)"
                                                       r"(\s+(appointment|date))*", low):
                    continue
                if header is not None:
                    block.append(line)
    flush_block()
    for k in list(fields):
        fields[k] = clean_value(k, fields[k])
    if not fields.get("cin"):
        m = CIN_RX.search(" ".join(pages))
        if m:
            fields["cin"] = m.group(0)
    return {"fields": {k: v for k, v in fields.items() if v}, "people": people, "charges": charges, "notes": notes}


def _col(header, center):
    return min(header, key=lambda h: abs(h[0] - center))[1]


def _rows_from_block(lines: list[str], header) -> list[dict]:
    rows, pre = [], []
    for line in lines:
        segs = _segments(line)
        first = segs[0][1] if segs else ""
        if re.fullmatch(r"\d{1,3}", first) and len(segs) >= 3:
            row = {"_name": list(pre)}
            pre = []
            for c, t in segs:
                col = _col(header, c + len(t) / 2)
                if col.startswith("sr"):
                    continue
                row.setdefault(col, [])
                row[col].append(t)
            row["_name"] += row.pop("name", [])
            rows.append(row)
        else:
            for c, t in segs:
                col = _col(header, c + len(t) / 2)
                if col == "name" or col.startswith("name"):
                    (rows[-1]["_name"] if rows else pre).append(t)
    out = []
    for r in rows:
        get = lambda *names: " ".join(next((r[k] for k in r if any(k.startswith(n) for n in names)), [])).strip()
        ident = get("din")
        out.append({
            "name": re.sub(r"\s+", " ", " ".join(r["_name"])).strip(),
            "din": "" if PAN_RX.match(ident) else ident,
            "pan": ident if PAN_RX.match(ident) else "",
            "designation": get("designation"),
            "category": get("category"),
            "appointment_date": iso_date(clean_value("", get("date of", "appointment"))),
            "cessation_date": iso_date(clean_value("", get("cessation"))),
            "signatory": get("signatory"),
        })
    return [p for p in out if p["name"]]


def parse_pdf(path: Path) -> dict | None:
    pages = pdf_text(path)
    text = "\n".join(pages)
    if len(text.strip()) < 80:
        return None                      # a scan - use parse_with_ai
    data = parse_text(pages)
    if not (data["fields"].get("cin") or data["fields"].get("llpin")):
        return None
    data["source"] = "pdf-text"
    return data


AI_PROMPT = """This is an Indian MCA (Ministry of Corporate Affairs) company or LLP master data printout.
Read it and return ONLY a JSON object:
{"fields": {"cin": "", "llpin": "", "name": "", "roc": "", "roc_registration_no": "", "incorporation_date": "DD/MM/YYYY",
 "email": "", "registered_office": "", "books_address": "", "listed": "", "company_category": "",
 "company_subcategory": "", "company_class": "", "authorised_capital": "", "paid_up_capital": "",
 "last_agm_date": "", "balance_sheet_date": "", "company_status": "", "small_company": "", "rd": ""},
 "people": [{"name": "", "din": "", "pan": "", "designation": "", "category": "", "appointment_date": "DD/MM/YYYY",
 "cessation_date": "", "signatory": ""}],
 "charges": ["one line per charge, if any"]}
Copy values exactly as printed. Use "" when a value is absent or shown as "-"."""


def parse_with_ai(db, path: Path) -> dict:
    from . import ai_client
    ai_client.require(db, client_data=True)
    data = ai_client.call_json(db, "mca-read", [ai_client.file_block(path), {"type": "text", "text": AI_PROMPT}],
                               max_tokens=4000)
    fields = {k: clean_value(k, str(v)) for k, v in (data.get("fields") or {}).items() if k in FIELD_LABELS or k in
              ("cin", "llpin", "name")}
    people = []
    for p in data.get("people") or []:
        people.append({k: (iso_date(clean_value("", str(p.get(k, "")))) if "date" in k else str(p.get(k, "")).strip())
                       for k in ("name", "din", "pan", "designation", "category", "appointment_date",
                                 "cessation_date", "signatory")})
    return {"fields": {k: v for k, v in fields.items() if v}, "people": [p for p in people if p["name"]],
            "charges": [str(c) for c in data.get("charges") or []], "notes": [], "source": "ai"}


# ------------------------------------------------------------------ entity type & roles
def entity_type(fields: dict) -> str:
    if fields.get("llpin"):
        return "LLP"
    cls = (fields.get("company_class") or "").lower()
    cin = fields.get("cin") or ""
    if "one person" in cls or "OPC" in cin:
        return "One Person Company"
    if cls.startswith("public") or cin[12:15] == "PLC":
        return "Public Limited"
    if cls.startswith("private") or cin[12:15] == "PTC":
        return "Private Limited"
    return ""


def role_for(designation: str, category: str = "") -> str:
    d = (designation or "").lower()
    if "independent" in (category or "").lower() or "independent" in d:
        return "Independent Director"
    for r in ROLES:
        if r.lower() == d:
            return r
    table = [("managing director", "Managing Director"), ("whole", "Whole-time Director"),
             ("additional", "Additional Director"), ("nominee", "Nominee Director"),
             ("company secretary", "Company Secretary"), ("cfo", "CFO"), ("chief financial", "CFO"),
             ("ceo", "CEO"), ("chief executive", "CEO"), ("designated partner", "Designated Partner"),
             ("partner", "Partner"), ("director", "Director")]
    for k, r in table:
        if k in d:
            return r
    return designation or "Director"


# ------------------------------------------------------------------ compare & propose
def _same(a, b, field="") -> bool:
    if field in DATE_FIELDS or field.endswith("_date"):
        return iso_date(str(a or "")) == iso_date(str(b or ""))
    if field in ("authorised_capital", "paid_up_capital"):
        return re.sub(r"[^\d]", "", str(a or "")) == re.sub(r"[^\d]", "", str(b or ""))
    return norm(a) == norm(b)


def name_key(n: str) -> str:
    return " ".join(sorted(norm(n).split()))


def compare(db, parsed: dict, entity: dict | None) -> list[dict]:
    """Every difference between the MCA data and the client master, one row each (with an id)."""
    changes = []
    f = parsed["fields"]
    cid = 0

    def add(**kw):
        nonlocal cid
        cid += 1
        kw.setdefault("accept", True)
        changes.append({"id": cid, **kw})

    cur = entity or {}
    for k, v in f.items():
        if k not in FIELD_LABELS:
            continue
        if not entity or not _same(cur.get(k), v, k):
            add(kind="field", field=k, label=FIELD_LABELS.get(k, k), old=cur.get(k) or "", new=v,
                action="set" if not cur.get(k) else "update")
    et = entity_type(f)
    if et and (not entity or not cur.get("type")):
        add(kind="field", field="type", label="Entity type", old=cur.get("type") or "", new=et, action="set")
    existing = db.entity_people(entity["id"], active_only=False) if entity else []
    matched = set()
    for p in parsed["people"]:
        m = None
        for x in existing:
            if (p.get("din") and (x.get("din") or "").strip() == p["din"]) or \
               (p.get("pan") and (x.get("pan") or "").strip().upper() == p["pan"]):
                m = x
                break
        if not m:
            for x in existing:
                if name_key(x["name"]) == name_key(p["name"]) or \
                        difflib.SequenceMatcher(None, norm(x["name"]), norm(p["name"])).ratio() > 0.92:
                    m = x
                    break
        role = role_for(p.get("designation"), p.get("category"))
        person = {"name": p["name"], "din": p.get("din", ""), "pan": p.get("pan", ""),
                  "role": role, "designation": p.get("designation") or role,
                  "appointment_date": p.get("appointment_date", ""), "cessation_date": p.get("cessation_date", "")}
        if not m:
            known = db.person_by_din(p.get("din")) if p.get("din") else None
            if known and norm(known["name"]) != norm(p["name"]):
                person["note"] = f"DIN already in the master as {known['name']} - that record will be linked"
            add(kind="person_add", label=f"Add {role.lower()}", person=person, note=person.get("note", ""),
                old="", new=f"{p['name']} (DIN {p.get('din') or p.get('pan') or '-'}), appointed "
                            f"{p.get('appointment_date') or '-'}" + (f", ceased {p['cessation_date']}"
                                                                     if p.get("cessation_date") else ""))
            continue
        matched.add(m["link_id"])
        diffs = []
        for k in ("name", "din", "pan"):
            if person[k] and not _same(m.get(k), person[k]):
                diffs.append((k, m.get(k) or "", person[k]))
        for k in ("appointment_date", "cessation_date"):
            if person[k] and not _same(m.get(k), person[k], k):
                diffs.append((k, m.get(k) or "", person[k]))
        if person["designation"] and not _same(m.get("designation") or m.get("role"), person["designation"]):
            diffs.append(("designation", m.get("designation") or m.get("role") or "", person["designation"]))
        for k, old, new in diffs:
            add(kind="person_update", label=f"{m['name']}: {k.replace('_', ' ')}", link_id=m["link_id"],
                person_id=m["id"], field=k, old=old, new=new)
    if entity:
        for x in existing:
            if x["link_id"] in matched or x.get("cessation_date"):
                continue
            if x["role"] in DIRECTOR_ROLES or x["role"] == "Designated Partner":
                add(kind="person_missing", label=f"{x['name']} is not in the MCA list", link_id=x["link_id"],
                    old=f"{x['role']} (DIN {x.get('din') or '-'})", new="Mark as ceased", accept=False,
                    field="cessation_date", value="")
    return changes


def propose(db, parsed: dict, source_name: str, stored_path: str, entity_id=None) -> dict:
    f = parsed["fields"]
    entity = db.entity(entity_id) if entity_id else db.entity_by_id_no(f.get("cin"), f.get("llpin"))
    if entity_id and entity:
        other_cin = (entity.get("cin") or entity.get("llpin") or "").upper()
        new_cin = (f.get("cin") or f.get("llpin") or "").upper()
        if other_cin and new_cin and other_cin != new_cin:
            raise ValueError(f"This MCA data is for {f.get('name')} ({new_cin}), not {entity['name']} ({other_cin}).")
    changes = compare(db, parsed, entity)
    iid = db.add_master_import(entity_id=entity["id"] if entity else None, source_name=source_name,
                               file_path=stored_path, parsed_json=json.dumps(parsed),
                               changes_json=json.dumps(changes), status="Pending" if changes else "No changes")
    db.audit("mca.upload", f"import {iid}: {f.get('name')} {f.get('cin') or f.get('llpin')} - {len(changes)} change(s)")
    return {"import_id": iid, "entity_id": entity["id"] if entity else None, "is_new": entity is None,
            "name": f.get("name"), "cin": f.get("cin") or f.get("llpin"), "changes": changes}


def apply_import(db, import_id: int, accept_ids: list[int] | None = None, edits: dict | None = None) -> int:
    """Write the approved changes. accept_ids None = everything marked accept; edits = {change_id: new value}."""
    imp = db.master_import(import_id)
    if not imp:
        raise ValueError("Import not found")
    if imp["status"] != "Pending":
        raise ValueError(f"This upload is already {imp['status'].lower()}.")
    changes = json.loads(imp["changes_json"] or "[]")
    parsed = json.loads(imp["parsed_json"] or "{}")
    edits = {int(k): v for k, v in (edits or {}).items()}
    chosen = [c for c in changes if (c["id"] in accept_ids if accept_ids is not None else c.get("accept"))]
    if not chosen:
        raise ValueError("Tick at least one change to approve, or reject the upload.")
    with db.tx():
        eid = imp["entity_id"]
        entity = db.entity(eid) if eid else {}
        upd = {}
        for c in chosen:
            if c["kind"] == "field":
                upd[c["field"]] = edits.get(c["id"], c["new"])
        if not eid:
            if not upd.get("name"):
                upd["name"] = parsed["fields"].get("name")
            upd["mca_updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            eid = db.save_entity(upd)
        elif upd:
            upd["mca_updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            db.save_entity({**entity, **upd})
        for c in chosen:
            if c["kind"] == "person_add":
                p = c["person"]
                existing = db.person_by_din(p["din"]) if p.get("din") else None
                pid = existing["id"] if existing else db.save_person(
                    {"name": edits.get(c["id"], p["name"]), "din": p["din"], "pan": p["pan"]})
                db.link_person(eid, pid, p["role"], p["designation"], p["appointment_date"],
                               cessation_date=p["cessation_date"])
            elif c["kind"] == "person_update":
                val = edits.get(c["id"], c["new"])
                if c["field"] in ("name", "din", "pan"):
                    person = db.person(c["person_id"])
                    db.save_person({**person, c["field"]: val})
                else:
                    link = db.one("SELECT * FROM entity_persons WHERE id=?", (c["link_id"],))
                    if link:
                        db.exec(f"UPDATE entity_persons SET {c['field']}=? WHERE id=?", (val, c["link_id"]))
            elif c["kind"] == "person_missing":
                val = edits.get(c["id"]) or parsed.get("fields", {}).get("_as_on") or datetime.now().strftime("%Y-%m-%d")
                db.exec("UPDATE entity_persons SET cessation_date=? WHERE id=?", (val, c["link_id"]))
        db.exec("UPDATE master_imports SET entity_id=? WHERE id=?", (eid, import_id))
        db.decide_master_import(import_id, "Approved", f"{len(chosen)} of {len(changes)} change(s) applied")
    src = db.data_file(imp["file_path"])
    if src and src.exists():
        try:
            fid, _ = db.add_client_file(eid, src, imp["source_name"] or src.name, "MCA master data",
                                        f"MCA master data ({datetime.now().strftime('%d-%m-%Y')})")
            db.update_client_file(fid, text_content="\n".join(pdf_text(src)) if src.suffix.lower() == ".pdf" else "",
                                  facts_json=json.dumps(facts_from_parsed(parsed)), extract_status="Read",
                                  extract_note="MCA master data")
        except Exception as e:  # pragma: no cover - the master update itself already succeeded
            db.audit("mca.file_warning", str(e))
    db.audit("mca.approve", f"import {import_id} -> entity {eid}: {len(chosen)} change(s)")
    return eid


def facts_from_parsed(parsed: dict) -> dict:
    f = parsed.get("fields", {})
    return {"document_type": "MCA master data", "entity_name": f.get("name", ""), "cin": f.get("cin", ""),
            "llpin": f.get("llpin", ""), "address": f.get("registered_office", ""), "email": f.get("email", ""),
            "dates": [{"label": FIELD_LABELS.get(k, k), "date": f[k]} for k in DATE_FIELDS if f.get(k)],
            "people": [{k: p.get(k, "") for k in ("name", "din", "pan", "designation", "appointment_date",
                                                  "cessation_date")} for p in parsed.get("people", [])]}

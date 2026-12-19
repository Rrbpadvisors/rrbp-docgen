"""v2.0 self-test: masters, MCA import + approval, client records, AI drafting (Claude replaced by a fake),
verification, approval, revisions, permissions, upgrade from v1.1, backup + restore.
Run:  python tests/test_v2.py      (prints OK when all checks pass; nothing is sent to Anthropic)"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_v2_test_")

from fastapi.testclient import TestClient  # noqa: E402

from docgen import ai_client, db as D, mca, paths  # noqa: E402
from web.app import app  # noqa: E402

H = {"X-DocGen": "1"}
SAMPLE_MCA = ROOT / "tests" / "data" / "mca_master_sample.pdf"
CALLS = []


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  ok -", msg)


# ------------------------------------------------------------------ fake Claude
STATE = {"tid": None}


def fake_claude(body, headers):
    content = body["messages"][0]["content"]
    text = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content if b.get("type") == "text")
    CALLS.append(text[:120])
    assert headers["x-api-key"] == "sk-ant-test"
    assert set(body) <= {"model", "max_tokens", "messages", "system"}, f"unexpected request fields: {set(body)}"
    if "APPROVED TEMPLATES" in text:
        if "unusual letter" in text:
            ans = {"template_id": None, "title": "Letter", "values": {}}
        else:
            ans = {"template_id": STATE["tid"], "reason": "bank account resolution",
                   "title": "Board resolution - bank account with HDFC Bank",
                   "values": {"custom.bank_name": "HDFC Bank Limited", "custom.bank_branch": "GIFT City Branch",
                              "custom.operating_instructions": "any two Directors jointly",
                              "meeting.number": "5th", "meeting.date": "2026-12-20", "meeting.time": "11:00 A.M.",
                              "meeting.venue": "the registered office of the Company",
                              "entity.name": "MUST BE IGNORED", "custom.not_a_field": "x"},
                   "signatory_name": "Arjun Mehta", "missing": [], "notes": ["Confirm the branch"]}
    elif "Draft the following document" in text:
        ans = {"title": "Letter to the bank", "blocks": [
            {"type": "title", "text": "Letter to the bank"},
            {"type": "paragraph", "text": "SUNRISE DEMO TRADING PRIVATE LIMITED (CIN U55100GJ2021PTC123456) requests ..."},
            {"type": "paragraph", "text": "Dated ________"},
            {"type": "signature", "text": "For SUNRISE DEMO TRADING PRIVATE LIMITED\nArjun Mehta\nDirector\nDIN 05551231"}],
               "missing": ["date of the letter"], "notes": []}
    elif "Requested change" in text and "made from a template" in text:
        if "change the wording" in text:
            ans = {"values": {}, "needs_wording_change": True, "note": "needs wording"}
        else:
            ans = {"values": {"custom.bank_branch": "Gurugram Sector 109 Branch"}, "needs_wording_change": False,
                   "note": "branch changed"}
    elif "Requested change" in text:
        ans = {"title": "Letter to the bank", "blocks": [{"type": "paragraph", "text": "Revised wording for SUNRISE DEMO "
                                                          "TRADING PRIVATE LIMITED"}], "missing": [], "note": "reworded"}
    elif "checking a draft" in text:
        ans = [{"severity": "warning", "message": "Amount in words missing", "found": "", "expected": "",
                "source": "draft"}]
    elif "MCA (Ministry of Corporate Affairs)" in text:
        ans = {"fields": {"cin": "U55100GJ2021PTC123456", "name": "SUNRISE DEMO TRADING PRIVATE LIMITED"}, "people": []}
    else:
        ans = {"document_type": "PAN card", "entity_name": "", "pan": "ABCPB1234K",
               "people": [{"name": "ARJUN MEHTA", "pan": "ABCPB1234K"}], "text": "INCOME TAX DEPARTMENT ARJUN MEHTA"}
    return {"content": [{"type": "text", "text": json.dumps(ans)}], "usage": {"input_tokens": 1000, "output_tokens": 200},
            "stop_reason": "end_turn"}


# ------------------------------------------------------------------ tests
def test_upgrade_from_v11():
    """A v1.1 database with near-duplicate categories upgrades cleanly."""
    path = Path(os.environ["RRBP_DOCGEN_HOME"]) / "v11.sqlite3"
    con = sqlite3.connect(path)
    con.executescript(D.SCHEMA)
    con.execute("ALTER TABLE generated ADD COLUMN app_version TEXT")
    con.execute("PRAGMA user_version = 1")
    for t, cat, dt in (("A", "Board Meetings", "Resolution"), ("B", "board meeting", "Resolutions"),
                       ("C", "GST & Tax Letters", "Letter"), ("D", "My Own Category", "Notice")):
        con.execute("INSERT INTO templates (title, category, doc_type) VALUES (?,?,?)", (t, cat, dt))
    con.execute("INSERT INTO entities (name, cin) VALUES ('Old Co Private Limited', 'U11111GJ2020PTC000001')")
    con.commit()
    con.close()
    db = D.Database(path)
    check(db.one("PRAGMA user_version")["user_version"] == D.SCHEMA_VERSION, "v1.1 database upgraded to v2 schema")
    cats = {r["title"]: r["category"] for r in db.q("SELECT title, category FROM templates")}
    check(cats["A"] == cats["B"] == "Board Meetings", "near-duplicate categories merged to one spelling")
    check("My Own Category" in db.categories(), "categories already in use were added to the master")
    check(len(set(db.doc_types())) == len(db.doc_types()), "no duplicate document types")
    check(any(p.name.startswith("pre-upgrade_v1") for p in (paths.data_dir() / "backups").glob("*.sqlite3")),
          "pre-upgrade copy of the database kept")
    check(db.entities()[0]["cin"] == "U11111GJ2020PTC000001", "client data kept through the upgrade")
    db.conn.close()


def test_masters(c):
    n = len(c.get("/api/masters").json()["category"])
    for dup in ("Board Meetings", "board meeting", "BOARD-MEETINGS", " Board  Meeting "):
        r = c.post("/api/masters/category", json={"name": dup}, headers=H)
        check(r.status_code == 400 and "already exists" in r.json()["detail"], f"duplicate category '{dup}' refused")
    r = c.post("/api/masters/category", json={"name": "Charge Documents"}, headers=H)
    check(r.status_code == 200, "new category added")
    cid = r.json()["id"]
    check(c.put(f"/api/masters/item/{cid}", json={"name": "IFSCA"}, headers=H).status_code == 400,
          "rename onto an existing name refused")
    lst = c.get("/api/masters").json()["category"]
    board = next(x for x in lst if x["name"] == "Board Meetings")
    check(board["used"] > 0, "usage count shown")
    check(c.delete(f"/api/masters/item/{board['id']}", headers=H).status_code == 400, "in-use category cannot be deleted")
    check(c.post(f"/api/masters/item/{cid}/merge", json={"into": board["id"]}, headers=H).status_code == 200, "merge works")
    check(len(c.get("/api/masters").json()["category"]) == n, "merged entry removed")
    tpl = c.get("/api/templates").json()["templates"][0]
    r = c.put(f"/api/templates/{tpl['id']}", json={"category": "Not A Real Category"}, headers=H)
    check(r.status_code == 400, "template cannot use a category outside the master")
    r = c.put(f"/api/templates/{tpl['id']}", json={"category": "board meeting"}, headers=H)
    check(r.status_code == 200 and c.get(f"/api/templates/{tpl['id']}").json()["template"]["category"] == "Board Meetings",
          "template category stored with the master spelling")


def mca_pdf_bytes():
    return SAMPLE_MCA.read_bytes()


def test_mca(c, staff):
    r = c.post("/api/mca/upload", files={"file": ("Master_Data.pdf", mca_pdf_bytes(), "application/pdf")}, headers=H)
    check(r.status_code == 200, "MCA PDF uploaded")
    j = r.json()
    check(j["is_new"] and j["cin"] == "U55100GJ2021PTC123456", "new client detected from CIN")
    check(len(j["people"]) == 3 and j["people"][2]["name"] == "KARANKUMAR BHARATBHAI DESAI", "3 directors read (wrapped name)")
    check(c.get("/api/entities", params={"search": "SUNRISE"}).json()["entities"] == [], "nothing saved before approval")
    r = staff.post(f"/api/mca/imports/{j['import_id']}/approve", json={}, headers=H)
    check(r.status_code == 403, "staff cannot approve master changes")
    addr = next(x for x in j["changes"] if x.get("field") == "registered_office")
    r = c.post(f"/api/mca/imports/{j['import_id']}/approve",
               json={"accept": [x["id"] for x in j["changes"]], "edits": {str(addr["id"]): addr["new"].replace("Sec, tor", "Sector")}},
               headers=H)
    check(r.status_code == 200, "partner approves the new client")
    eid = r.json()["entity_id"]
    e = c.get(f"/api/entities/{eid}").json()
    check(e["entity"]["name"] == "SUNRISE DEMO TRADING PRIVATE LIMITED" and e["entity"]["type"] == "Private Limited",
          "client created with type")
    check("Sector 9" in e["entity"]["registered_office"], "edited value saved")
    check(e["entity"]["incorporation_date"] == "2021-12-01" and e["entity"]["small_company"] == "Yes", "MCA fields saved")
    check(len([p for p in e["people"] if p["din"]]) == 3, "directors linked with DINs")
    check(e["files"] == 1, "MCA PDF filed in the client's records")
    # second upload of the same data -> no changes
    r = c.post("/api/mca/upload", files={"file": ("again.pdf", mca_pdf_bytes(), "application/pdf")},
               data={"entity_id": str(eid)}, headers=H).json()
    check(r["entity_id"] == eid and not r["is_new"], "same CIN matched to the existing client")
    check(all(x.get("field") == "registered_office" for x in r["changes"]),
          "only the hand-corrected address differs on re-upload")
    c.post(f"/api/mca/imports/{r['import_id']}/reject", json={"note": "keep my spelling"}, headers=H)
    check(c.get(f"/api/mca/imports/{r['import_id']}").json()["status"] == "Rejected", "upload rejected, master unchanged")
    # a changed MCA record: proposals only, applied selectively
    parsed = mca.parse_pdf(SAMPLE_MCA)
    parsed["fields"]["registered_office"] = "Unit 1621, Signature Building, GIFT City, Gandhinagar 382050"
    parsed["people"][1]["cessation_date"] = "2026-11-30"
    parsed["people"].append({"name": "RAVI KUMAR", "din": "08888888", "pan": "", "designation": "Additional Director",
                             "category": "Professional", "appointment_date": "2026-12-01", "cessation_date": "",
                             "signatory": "Yes"})
    db = D.Database()
    prop = mca.propose(db, parsed, "update.pdf", "", eid)
    kinds = sorted(x["kind"] for x in prop["changes"])
    check(kinds == ["field", "person_add", "person_update"], f"changes listed: {kinds}")
    check("GIFT" not in c.get(f"/api/entities/{eid}").json()["entity"]["registered_office"], "pending change not applied yet")
    add = next(x for x in prop["changes"] if x["kind"] == "person_add")
    ceased = next(x for x in prop["changes"] if x["kind"] == "person_update")
    r = c.post(f"/api/mca/imports/{prop['import_id']}/approve", json={"accept": [add["id"], ceased["id"]]}, headers=H)
    check(r.status_code == 200, "selected changes approved")
    e = c.get(f"/api/entities/{eid}").json()
    check("GIFT" not in e["entity"]["registered_office"], "unticked change not applied")
    check(any(p["name"] == "RAVI KUMAR" for p in e["people"]), "new director added")
    check(next(p for p in e["people"] if p["name"] == "NEHA MEHTA")["cessation_date"] == "2026-11-30", "cessation recorded")
    # wrong company for this client
    other = dict(parsed, fields=dict(parsed["fields"], cin="U12345GJ2020PTC000999"))
    try:
        mca.propose(db, other, "x.pdf", "", eid)
        check(False, "mismatched CIN refused")
    except ValueError:
        check(True, "MCA data of another company refused for this client")
    db.conn.close()
    # duplicate CIN refused
    r = c.post("/api/entities", json={"name": "Copy", "cin": "u55100gj2021ptc123456"}, headers=H)
    check(r.status_code == 400 and "already" in r.json()["detail"], "second client with the same CIN refused")
    return eid


def test_records(c, eid):
    from docx import Document
    buf = io.BytesIO()
    d = Document()
    d.add_paragraph("Board resolution of SUNRISE DEMO TRADING PRIVATE LIMITED, CIN U55100GJ2021PTC123456. "
                    "Mr. Arjun Mehta (DIN: 05551231) was authorised.")
    d.save(buf)
    files = [("files", ("old_resolution.docx", buf.getvalue(), "application/octet-stream")),
             ("files", ("pan_card.png", b"\x89PNG\r\n\x1a\n" + b"0" * 200, "image/png")),
             ("files", ("notes.exe", b"MZ", "application/octet-stream"))]
    r = c.post(f"/api/entities/{eid}/files", files=files, headers=H).json()
    check(len(r["added"]) == 2 and r["skipped"] == ["notes.exe"], "folder-style upload: allowed files kept, others skipped")
    st = {a["name"]: a["status"] for a in r["added"]}
    check(st["old_resolution.docx"] == "Read", "Word file read without AI")
    check(st["pan_card.png"] == "Needs AI reading", "image waits for AI when AI is off")
    r2 = c.post(f"/api/entities/{eid}/files", files=files[:1], headers=H).json()
    check(r2["duplicates"] == ["old_resolution.docx"], "same file not stored twice")
    lst = c.get(f"/api/entities/{eid}/files").json()["files"]
    doc = next(f for f in lst if f["filename"] == "old_resolution.docx")
    check(doc["kind"] == "Board / general resolution", "kind guessed from the file name")
    check(doc["facts"]["cin"] == "U55100GJ2021PTC123456" and doc["facts"]["people"][0]["din"] == "05551231",
          "facts (CIN, DIN) extracted")
    check(c.get(f"/api/files/{doc['id']}/download").status_code == 200, "record downloadable")
    return next(f for f in lst if f["filename"] == "pan_card.png")["id"]


def test_drafting_without_ai(c, eid):
    r = c.post("/api/assistant/draft", data={"instruction": "Board resolution for opening a bank account for Sunrise Demo Trading"},
               headers=H)
    check(r.status_code == 200, "draft created with AI off (keyword template match)")
    d = c.get(f"/api/drafts/{r.json()['draft_id']}").json()
    check(d["entity_id"] == eid and d["mode"] == "template", "client found from the instruction")
    check(d["status"] == "Draft" and d["current_rev"] == 1, "saved in the library as revision 1")
    check(d["checks"]["errors"] > 0, "missing values flagged as errors")
    miss = {m["key"] for m in d["missing"]}
    check("custom.bank_name" in miss, "missing fields listed")
    vals = {"custom.bank_name": "ICICI Bank Limited", "custom.bank_branch": "Ahmedabad",
            "custom.operating_instructions": "any one Director", "meeting.number": "4th", "meeting.date": "2026-12-22",
            "meeting.time": "4:00 P.M.", "meeting.venue": "the registered office", "signatory.address": "Gurugram"}
    r = c.put(f"/api/drafts/{d['id']}", json={"values": vals, "note": "filled"}, headers=H).json()
    check(r["rev"] == 2 and not r["missing"], "values filled -> revision 2, nothing missing")
    rep = c.post(f"/api/drafts/{d['id']}/verify", json={}, headers=H).json()
    check(rep["errors"] == 0, f"no errors after filling ({[i['message'] for i in rep['issues']]})")
    text = c.get(f"/api/drafts/{d['id']}").json()["text"]
    check("ICICI Bank Limited" in text and "SUNRISE DEMO TRADING PRIVATE LIMITED" in text, "draft text has client + values")
    return d["id"]


def test_drafting_with_ai(c, staff, eid, pan_id=None):
    db = D.Database()
    STATE["tid"] = next(t["id"] for t in db.templates() if t["title"].startswith("CTC - Opening"))
    db.conn.close()
    ai_client.TRANSPORT = fake_claude
    s = c.put("/api/settings", json={"ai_enabled": "1", "ai_key": "sk-ant-test", "ai_client_data": "1"}, headers=H)
    check(s.status_code == 200, "AI switched on")
    r = staff.post("/api/assistant/draft", data={"instruction": "Prepare the board resolution for opening a current "
                                                 "account with HDFC Bank, GIFT City for Sunrise Demo Trading; meeting on "
                                                 "20 December 2026; Arjun Mehta to sign"},
                   files=[("files", ("kyc.pdf", b"%PDF-1.4 scanned", "application/pdf"))], headers=H)
    check(r.status_code == 200, f"AI draft created by staff {r.text[:200]}")
    did = r.json()["draft_id"]
    d = c.get(f"/api/drafts/{did}").json()
    check(d["title"] == "Board resolution - bank account with HDFC Bank", "title from Claude")
    vals = {f["key"]: f for g in d["fields"] for f in g["fields"]}
    check(vals["custom.bank_name"]["value"] == "HDFC Bank Limited", "values taken from the instruction")
    check(vals["entity.name"]["value"] == "SUNRISE DEMO TRADING PRIVATE LIMITED", "client fields stay from the master")
    check(d["signatory_link_id"] is not None, "signatory matched by name")
    check(any("Confirm the branch" in n for n in d["notes"]["notes"]), "Claude's review notes kept")
    check(d["checks"]["ai"] is True and any(i["code"] == "ai" for i in d["checks"]["issues"]), "AI verification ran")
    r = c.post(f"/api/drafts/{did}/revise", json={"instruction": "change the branch to Gurugram"}, headers=H).json()
    check(r["rev"] == 2, "AI change -> new revision")
    check("Gurugram Sector 109 Branch" in c.get(f"/api/drafts/{did}").json()["text"], "change applied")
    check(c.post(f"/api/drafts/{did}/restore", json={"rev": 1}, headers=H).json()["rev"] == 3,
          "older revision restored as a new revision")
    # free drafting when no template fits
    r = c.post("/api/assistant/draft", data={"instruction": "An unusual letter to the bank for Sunrise Demo Trading"}, headers=H)
    fd = c.get(f"/api/drafts/{r.json()['draft_id']}").json()
    check(fd["mode"] == "ai" and fd["body"]["blocks"], "no template -> Claude drafts from scratch")
    check(any(i["code"] == "blank" for i in fd["checks"]["issues"]), "blank in free draft flagged")
    r = c.post(f"/api/drafts/{fd['id']}/revise", json={"instruction": "reword it"}, headers=H).json()
    check("Revised wording" in c.get(f"/api/drafts/{fd['id']}").json()["text"], "free draft revised by Claude")
    # wording change on a template draft converts it to an editable AI draft
    r = c.post(f"/api/drafts/{did}/revise", json={"instruction": "change the wording of the second paragraph"},
               headers=H).json()
    check(c.get(f"/api/drafts/{did}").json()["mode"] == "ai", "wording change converts template draft to AI draft")
    if pan_id:
        r = c.post(f"/api/files/{pan_id}/read", json={"ai": True}, headers=H).json()
        check(r["status"] == "Read (AI)" and r["facts"]["pan"] == "ABCPB1234K", "scanned image read by Claude")
    usage = c.get("/api/ai/usage").json()
    check(usage["calls"] >= 6 and usage["total_usd"] > 0, "AI usage logged with cost estimate")
    return did, fd["id"]


def test_verification_and_approval(c, staff, eid, did):
    from docx import Document
    doc = Document()
    for line in ("CERTIFIED TRUE COPY OF THE RESOLUTION OF SUNRISE DEMO TRADNG PRIVATE LIMITED",
                 "CIN U55100GJ2021PTC123999",
                 "Meeting held on 31/02/2026 at the registered office.",
                 "Arjun Mehta (DIN: 05551232), Director",
                 "Neha Mehta, Director"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    r = c.post(f"/api/drafts/{did}/upload", files={"file": ("edited.docx", buf.getvalue(), "application/octet-stream")},
               headers=H)
    check(r.status_code == 200, "edited Word uploaded as a new revision")
    ai_client.TRANSPORT = None
    c.put("/api/settings", json={"ai_enabled": "0"}, headers=H)
    rep = c.post(f"/api/drafts/{did}/verify", json={}, headers=H).json()
    codes = {i["code"] for i in rep["issues"]}
    for code, what in (("cin", "wrong CIN"), ("name", "misspelt company name"), ("date", "impossible date 31/02"),
                       ("din-name", "DIN next to the wrong person"), ("ceased", "ceased director named")):
        check(code in codes, f"verification catches {what}")
    check(staff.post(f"/api/drafts/{did}/approve", json={}, headers=H).status_code == 403, "staff cannot approve")
    r = c.post(f"/api/drafts/{did}/approve", json={}, headers=H)
    check(r.status_code == 400 and "error" in r.json()["detail"], "approval blocked while errors are open")
    ov = {i["id"]: "Checked with the client's records" for i in rep["issues"] if i["severity"] == "error"}
    r = c.post(f"/api/drafts/{did}/approve", json={"overrides": ov}, headers=H)
    check(r.status_code == 200 and r.json()["docx"], "approved with written reasons -> final document filed")
    d = c.get(f"/api/drafts/{did}").json()
    check(d["status"] == "Approved" and d["approved_by"] == "partner", "status Approved, approver recorded")
    check(all(i.get("override") for i in d["checks"]["issues"] if i["severity"] == "error"), "reasons stored with checks")
    check(c.put(f"/api/drafts/{did}", json={"values": {}}, headers=H).status_code == 400, "approved draft is locked")
    check(c.get(f"/api/drafts/{did}/file").status_code == 200, "final Word downloadable")
    hist = c.get("/api/history").json()
    check(any(h["id"] == d["generated_id"] for h in hist["history"]), "final document in History with fingerprint")
    check(c.post(f"/api/drafts/{did}/reopen", headers=H).status_code == 200, "partner can reopen")
    check(c.get(f"/api/drafts/{did}").json()["status"] == "Draft", "reopened for changes")


def test_library_and_permissions(c, staff, eid):
    lst = c.get("/api/drafts").json()
    check(len(lst["drafts"]) >= 3 and "Draft" in lst["counts"], "drafts library lists every draft with counts")
    check(len(c.get("/api/drafts", params={"entity_id": eid}).json()["drafts"]) >= 3, "client-wise filter")
    mine = staff.get("/api/drafts").json()["drafts"]
    by_partner = next(x for x in mine if x["created_by"] == "partner")
    check(staff.delete(f"/api/drafts/{by_partner['id']}", headers=H).status_code == 403,
          "staff cannot delete someone else's draft")
    st = c.post(f"/api/drafts/{by_partner['id']}/status", json={"status": "In review"}, headers=H)
    check(st.status_code == 200, "draft submitted for review")
    dash = c.get("/api/dashboard").json()
    check(dash["pending"]["in_review"] >= 1, "dashboard shows drafts awaiting review")
    ent = c.get(f"/api/entities/{eid}").json()
    check(len(ent["drafts"]) >= 3 and ent["files"] >= 3 and len(ent["imports"]) >= 3, "client page shows drafts, records, MCA uploads")


def test_backup_restore(c, eid):
    r = c.post("/api/backup", headers=H)
    check(r.status_code == 200, "backup made")
    lst = c.get("/api/backups").json()["backups"]
    name = next(b["name"] for b in lst if b["kind"] == "backup")
    z = c.get(f"/api/backups/{name}/download")
    check(z.status_code == 200 and z.content[:2] == b"PK", "backup downloadable")
    with zipfile.ZipFile(io.BytesIO(z.content)) as zz:
        names = zz.namelist()
        man = json.loads(zz.read("manifest.json"))
    check("docgen.sqlite3" in names and any(n.startswith("client_files/") for n in names)
          and any(n.startswith("drafts/") for n in names), "backup has database, client records and drafts")
    check(man["schema"] == D.SCHEMA_VERSION and man["rows"]["entities"] >= 1, "backup manifest written")
    info = c.post("/api/restore/check", files={"file": ("b.zip", z.content, "application/zip")}, headers=H).json()
    check(info["clients"] >= 1, "backup checked before restore")
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as zz:
        zz.writestr("hello.txt", "x")
    r = c.post("/api/restore/check", files={"file": ("x.zip", bad.getvalue(), "application/zip")}, headers=H)
    check(r.status_code == 400, "a zip that is not a backup is refused")
    # change data, restore, data back
    c.post("/api/entities", json={"name": "Added After Backup Pvt Ltd"}, headers=H)
    c.delete(f"/api/drafts/{c.get('/api/drafts').json()['drafts'][0]['id']}", headers=H)
    n_drafts = len(c.get("/api/drafts").json()["drafts"])
    r = c.post("/api/restore", files={"file": ("b.zip", z.content, "application/zip")}, headers=H)
    check(r.status_code == 200 and r.json()["safety_backup"].startswith("RRBP_DocGen_before-restore"),
          "restored, with a safety copy of the data being replaced")
    c.post("/api/login", json={"username": "partner", "password": "Partner2026pass"}, headers=H)
    names = [e["name"] for e in c.get("/api/entities").json()["entities"]]
    check("Added After Backup Pvt Ltd" not in names and "SUNRISE DEMO TRADING PRIVATE LIMITED" in names, "data back as at backup")
    check(len(c.get("/api/drafts").json()["drafts"]) == n_drafts + 1, "deleted draft back after restore")
    d = c.get("/api/drafts").json()["drafts"][0]
    check(c.get(f"/api/drafts/{d['id']}/file").status_code == 200, "draft files restored too")
    newer = io.BytesIO()
    tmpdb = Path(os.environ["RRBP_DOCGEN_HOME"]) / "newer.sqlite3"
    con = sqlite3.connect(tmpdb)
    con.execute(f"PRAGMA user_version = {D.SCHEMA_VERSION + 5}")
    con.execute("CREATE TABLE entities (id INTEGER)")
    con.close()
    with zipfile.ZipFile(newer, "w") as zz:
        zz.write(tmpdb, "docgen.sqlite3")
    r = c.post("/api/restore/check", files={"file": ("n.zip", newer.getvalue(), "application/zip")}, headers=H)
    check(r.status_code == 400 and "newer" in r.json()["detail"], "backup from a newer version refused")


def main():
    test_upgrade_from_v11()
    os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_v2_app_")
    with TestClient(app) as c, TestClient(app) as staff:
        code = (paths.data_dir() / "setup_code.txt").read_text()
        c.post("/api/setup", json={"code": code, "username": "partner", "full_name": "Partner",
                                   "password": "Partner2026pass"}, headers=H)
        c.post("/api/users", json={"username": "staff", "full_name": "Staff", "password": "Staff2026pass",
                                   "role": "staff"}, headers=H)
        staff.post("/api/login", json={"username": "staff", "password": "Staff2026pass"}, headers=H)
        test_masters(c)
        eid = test_mca(c, staff)
        pan_id = test_records(c, eid)
        test_drafting_without_ai(c, eid)
        did, _free = test_drafting_with_ai(c, staff, eid, pan_id)
        test_verification_and_approval(c, staff, eid, did)
        test_library_and_permissions(c, staff, eid)
        test_backup_restore(c, eid)
    print("OK - all v2 checks passed")


if __name__ == "__main__":
    main()

"""Web app self-test: setup, sign-in, roles, generation, downloads, studio, backup.
Run:  python tests/test_web.py      (prints OK when all checks pass; PDFs need Word or LibreOffice)"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_web_test_")

from fastapi.testclient import TestClient  # noqa: E402

from docgen import paths  # noqa: E402
from web.app import app  # noqa: E402

H = {"X-DocGen": "1"}


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main():
    with TestClient(app) as c:
        check(c.get("/api/session").json()["needs_setup"], "fresh install needs setup")
        code = (paths.data_dir() / "setup_code.txt").read_text()
        check(c.post("/api/setup", json={"code": "BAD", "username": "a", "password": "Abcdefgh123"}, headers=H)
              .status_code == 400, "wrong setup code rejected")
        check(c.post("/api/login", json={}).status_code == 403, "CSRF header required")
        r = c.post("/api/setup", json={"code": code, "username": "partner", "full_name": "Partner",
                                       "password": "Partner2026pass"}, headers=H)
        check(r.status_code == 200 and r.json()["user"]["role"] == "admin", "first admin created")
        check(c.get("/api/dashboard").json()["stats"]["templates"] == 10, "starter templates")

        tpl = {t["title"]: t["id"] for t in c.get("/api/templates").json()["templates"]}
        e = c.get("/api/entities").json()["entities"][0]
        ed = c.get(f"/api/entities/{e['id']}").json()
        mid = ed["meetings"][0]["id"]
        p = dict(template_ids=[tpl["CTC - Opening of Bank Account"]], entity_id=str(e["id"]), meeting_id=str(mid),
                 mode="single", director_ids=[x["link_id"] for x in ed["people"]])
        f = c.post("/api/generate/form", json=p, headers=H).json()
        vals = {fl["key"]: fl["value"] for g in f["groups"] for fl in g["fields"]}
        check(vals.get("entity.name") == e["name"], "form pre-filled from master")
        vals["custom.bank_name"] = "HDFC Bank Limited"
        text = c.post("/api/generate/preview", json={**p, "values": vals}, headers=H).json()["text"]
        check("HDFC Bank Limited" in text and "DEMO FINTECH" in text, "preview rendered")

        pdf_ok = c.get("/api/meta").json()["pdf"]
        want_pdf = pdf_ok["word"] or pdf_ok["libreoffice"]
        r = c.post("/api/generate/run", json={**p, "values": vals,
                                              "options": {"layout": "letterhead", "docx": True, "pdf": want_pdf}},
                   headers=H).json()
        res = r["results"][0]
        check(c.get("/api/download", params={"path": res["docx"]}).status_code == 200, "download docx")
        check(c.get("/api/download", params={"path": "../docgen.sqlite3"}).status_code == 404, "path traversal blocked")
        if want_pdf:
            check(c.get("/api/download", params={"path": res["pdf"]}).content[:4] == b"%PDF", "download pdf")
        check(c.get(f"/api/history/{res['id']}/verify").json()["unchanged"], "fingerprint verifies")

        a = c.post("/api/studio/analyze", data={"use_sample": "1"}, headers=H).json()
        check(len(a["candidates"]) >= 10, "studio detection")
        sv = c.post("/api/studio/save", json={"session": a["session"], "candidates": a["candidates"],
                                              "meta": {"title": "Test template", "approve": True}}, headers=H).json()
        check(sv["status"] == "Approved" and sv["replacements"] > 10, "studio save")

        check(c.post("/api/users", json={"username": "staff1", "full_name": "Staff", "password": "Staff2026pass",
                                         "role": "staff"}, headers=H).status_code == 200, "add staff")
        check("RRBP_DocGen_backup_" in c.post("/api/backup", headers=H).json()["file"], "backup")
        c.post("/api/logout", headers=H)
        check(c.get("/api/dashboard").status_code == 401, "signed out")

        c.post("/api/login", json={"username": "staff1", "password": "Staff2026pass"}, headers=H)
        check(c.post(f"/api/templates/{sv['id']}/status", json={"status": "Retired"}, headers=H).status_code == 403,
              "staff cannot approve/retire")
        check(c.get("/api/settings").status_code == 403, "staff cannot open settings")
        for _ in range(5):
            c.post("/api/login", json={"username": "partner", "password": "wrong"}, headers=H)
        check("Too many" in c.post("/api/login", json={"username": "partner", "password": "Partner2026pass"},
                                   headers=H).json()["detail"], "lockout after 5 wrong passwords")
    print("OK - all web checks passed")


if __name__ == "__main__":
    main()

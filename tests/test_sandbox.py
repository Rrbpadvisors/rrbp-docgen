"""Browser test copy self-test: the dispatcher used inside the browser, run here with normal Python.
Run:  python tests/test_sandbox.py      (prints OK when all checks pass)"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_sandbox_test_")
os.environ["DOCGEN_ENV"] = "sandbox"

from web import sandbox as SB  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


class Client:
    token = None

    def call(self, method, path, body=None, form=None, files=None):
        path, _, query = path.partition("?")
        r = asyncio.run(SB.dispatch(method, path, query, json.dumps(body) if body is not None else None,
                                    form, files, self.token))
        if r["token"] is not None:
            self.token = r["token"] or None
        data = json.loads(r["body"]) if r["headers"]["content-type"] == "application/json" else r["body"]
        return r["status"], data, r["headers"]


def main():
    info = SB.init()
    check(info["env"] == "sandbox", "sandbox environment")
    c = Client()
    s, d, _ = c.call("GET", "/api/session")
    check(d["user"] is None and not d["needs_setup"] and d["app"]["demo_logins"], "demo accounts ready")
    check(c.call("GET", "/api/dashboard")[0] == 401, "sign-in required")
    s, d, _ = c.call("POST", "/api/login", {"username": "partner", "password": "Partner2026"})
    check(s == 200 and c.token and d["user"]["role"] == "admin", "partner signs in")

    tpl = {t["title"]: t["id"] for t in c.call("GET", "/api/templates")[1]["templates"]}
    e = c.call("GET", "/api/entities")[1]["entities"][0]
    ed = c.call("GET", f"/api/entities/{e['id']}")[1]
    p = dict(template_ids=[tpl["CTC - Opening of Bank Account"]], entity_id=e["id"], meeting_id=ed["meetings"][0]["id"],
             mode="single", director_ids=[x["link_id"] for x in ed["people"]])
    form = c.call("POST", "/api/generate/form", p)[1]
    vals = {f["key"]: f["value"] for g in form["groups"] for f in g["fields"]}
    vals["custom.bank_name"] = "HDFC Bank Limited"
    check("HDFC Bank Limited" in c.call("POST", "/api/generate/preview", {**p, "values": vals})[1]["text"], "preview")
    s, data, h = c.call("POST", "/api/generate/preview-pdf", {**p, "values": vals, "options": {"layout": "firm"}})
    check(s == 200 and data[:2] == b"PK" and "wordprocessingml" in h["content-type"], "Word preview instead of PDF")
    s, r, _ = c.call("POST", "/api/generate/run", {**p, "values": vals, "options": {"docx": True, "pdf": True}})
    res = r["results"][0]
    check(s == 200 and res["docx"] and not res["pdf"] and any("server version" in w for w in res["warnings"]),
          "Word made, PDF explained")
    s, data, h = c.call("GET", "/api/download?" + __import__("urllib.parse").parse.urlencode({"path": res["docx"]}))
    check(s == 200 and data[:2] == b"PK" and "attachment" in h.get("content-disposition", ""), "download Word")
    s, data, _ = c.call("POST", "/api/download-zip", {"paths": [res["docx"]], "name": "x"})
    check(s == 200 and data[:2] == b"PK", "zip download")

    sample = next((Path(os.environ["RRBP_DOCGEN_HOME"]) / "samples").glob("*.docx"))
    s, a, _ = c.call("POST", "/api/studio/analyze", form={}, files=[["file", sample.name, sample.read_bytes()]])
    check(s == 200 and len(a["candidates"]) >= 10, "upload a sample to Template Studio")
    s, sv, _ = c.call("POST", "/api/studio/save", {"session": a["session"], "candidates": a["candidates"],
                                                    "meta": {"title": "Sandbox template", "approve": True}})
    check(s == 200 and sv["status"] == "Approved", "save template")
    # v2 routes: numbers in the address must arrive as numbers (draft files are named D00001_r2.docx)
    mca = Path(__file__).resolve().parent / "data" / "mca_master_sample.pdf"
    s, up, _ = c.call("POST", "/api/mca/upload", form={}, files=[["file", mca.name, mca.read_bytes()]])
    check(s == 200 and up["is_new"], f"MCA PDF read in the test copy ({s} {str(up)[:300]})")
    s, ap, _ = c.call("POST", f"/api/mca/imports/{up['import_id']}/approve", {})
    check(s == 200, "MCA import approved")
    eid = ap["entity_id"]
    s, dr, _ = c.call("POST", "/api/assistant/draft", form={"instruction": "Board resolution for opening a bank account",
                                                            "entity_id": str(eid)}, files=[])
    check(s == 200, f"assistant draft {dr}")
    s, r, _ = c.call("PUT", f"/api/drafts/{dr['draft_id']}", {"values": {"custom.bank_name": "HDFC Bank Limited"}})
    check(s == 200 and r["rev"] == 2, f"draft edited -> revision 2 ({r})")
    s, r, _ = c.call("POST", f"/api/entities/{eid}/files", form={},
                     files=[["files", "note.txt", b"CIN U55100GJ2021PTC123456"]])
    check(s == 200 and r["added"], f"client record added ({r})")
    s, r, _ = c.call("POST", f"/api/drafts/{dr['draft_id']}/verify", {})
    check(s == 200 and "issues" in r, "checks run")
    s, logo, h = c.call("GET", "/api/logo")
    check(s == 200 and h["content-type"].startswith("image/"), "logo")

    c.call("POST", "/api/logout")
    check(c.token is None and c.call("GET", "/api/dashboard")[0] == 401, "sign out")
    c.call("POST", "/api/login", {"username": "staff", "password": "Staff2026a"})
    check(c.call("POST", f"/api/templates/{sv['id']}/status", {"status": "Retired"})[0] == 403, "staff limits kept")
    check(c.call("GET", "/api/nothing")[0] == 404, "unknown route")
    print("OK - browser test copy dispatcher passed")


if __name__ == "__main__":
    main()

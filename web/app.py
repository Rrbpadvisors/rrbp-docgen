"""RRBP DocGen - web application (FastAPI).  RRBP Advisors | www.rrbp.in

Same engine, templates and outputs as the desktop app; adds sign-in, roles and a shared database
so the whole team (GIFT City | Ahmedabad | Delhi | Mumbai) works from one library and one client master.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from docgen import APP_VERSION, FIRM_NAME, FIRM_WEBSITE, ai_assist, ai_client, db as D, detector, exporter, layout, paths
from docgen import records as R
from docgen import samples, templater
from docgen.docxutil import doc_text, open_any, resolve, soffice_path
from docgen.formatters import FILTER_HELP

from . import auth, service as S

STATIC = Path(__file__).parent / "static"
ENV = (os.environ.get("DOCGEN_ENV") or "live").lower()          # live | test | local
COMMIT = (os.environ.get("GIT_SHA") or "dev")[:7]
COOKIE = "rrbp_docgen_session"
db: D.Database = None  # set at start-up
MAX_UPLOAD_MB = 25


# ================================================================== start-up
def _auto_backup_loop():
    while True:
        try:
            folder = db.get_setting("backup_dir") or str(paths.data_dir() / "backups")
            last = db.get_setting("last_backup")
            due = not last or datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S") > timedelta(hours=23)
            if db.get_setting("auto_backup", "1") == "1" and due:
                D.set_user("system")
                db.backup(folder)
        except Exception as e:  # pragma: no cover
            print("Automatic backup failed:", e)
        time.sleep(3600)


def startup(print_banner=True):
    """Open the database and prepare first-run data. Used by the server (lifespan) and the browser test copy."""
    global db
    db = D.Database()
    auth.init(db)
    samples.seed(db)
    if not db.get_setting("web_initialised"):
        db.set_setting("output_dir", str(paths.data_dir() / "outputs"))
        db.set_setting("web_initialised", "1")
    if print_banner:
        print(f"  RRBP DocGen {APP_VERSION} ({COMMIT}) - {ENV.upper()} environment - data: {paths.data_dir()}",
              flush=True)
        if auth.user_count(db) == 0:
            code = auth.setup_code()
            print("\n" + "=" * 64 + f"\n  RRBP DocGen first-time setup code:  {code}\n"
                  f"  Open the app in a browser and enter this code to create the first partner account.\n"
                  f"  (also saved in {paths.data_dir() / 'setup_code.txt'})\n" + "=" * 64 + "\n", flush=True)
    return db


@asynccontextmanager
async def lifespan(_app):
    startup()
    threading.Thread(target=_auto_backup_loop, daemon=True).start()
    yield


app = FastAPI(title="RRBP DocGen", version=APP_VERSION, lifespan=lifespan, docs_url=None, redoc_url=None)


@app.exception_handler(ValueError)
@app.exception_handler(ai_client.AIError)
async def plain_error(_request: Request, exc: Exception):
    """Business-rule problems (duplicate CIN, unknown category, AI switched off...) -> a plain message."""
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.middleware("http")
async def security(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.method in ("POST", "PUT", "DELETE", "PATCH"):
        # browsers cannot send this header cross-site without CORS (which is not enabled) -> CSRF protection
        if request.headers.get("x-docgen") != "1":
            return JSONResponse({"detail": "Missing request header"}, status_code=403)
        cl = request.headers.get("content-length")
        if cl and int(cl) > MAX_UPLOAD_MB * 1024 * 1024:
            return JSONResponse({"detail": f"File is larger than {MAX_UPLOAD_MB} MB"}, status_code=413)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; frame-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'")
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ================================================================== auth dependencies
async def current(request: Request) -> dict:
    u = auth.session_user(db, request.cookies.get(COOKIE))
    if not u:
        raise HTTPException(401, "Please sign in.")
    D.set_user(u["username"])
    return u


async def admin(u: dict = Depends(current)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Only a partner / admin can do this.")
    return u


def bad(msg, code=400):
    raise HTTPException(code, msg)


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


async def _save_upload(f: UploadFile, allowed: tuple[str, ...]) -> Path:
    ext = Path(f.filename or "").suffix.lower()
    if ext not in allowed:
        bad(f"Please upload a {' / '.join(allowed)} file.")
    d = paths.sub("tmp") / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch for ch in Path(f.filename).stem if ch.isalnum() or ch in " -_()")[:80] or "upload"
    out = d / f"{uuid.uuid4().hex[:8]}_{stem}{ext}"
    with open(out, "wb") as fh:
        shutil.copyfileobj(f.file, fh)
    return out


# ================================================================== session
@app.get("/api/health")
def health():
    """Used by the deploy script and uptime checks. No sign-in needed; reveals no data."""
    db.one("SELECT 1 AS ok")
    return {"ok": True, "version": APP_VERSION, "commit": COMMIT, "env": ENV}


@app.get("/api/session")
def session(request: Request):
    u = auth.session_user(db, request.cookies.get(COOKIE))
    return {"user": auth.public(u), "needs_setup": auth.user_count(db) == 0,
            "app": {"version": APP_VERSION, "firm": FIRM_NAME, "website": FIRM_WEBSITE,
                    "env": ENV, "commit": COMMIT, "demo_logins": ENV == "sandbox"}}


@app.post("/api/setup")
def setup(body: dict, request: Request, response: Response):
    if auth.user_count(db) > 0:
        bad("Setup is already complete.", 409)
    if (body.get("code") or "").strip().upper() != auth.setup_code():
        bad("The setup code is not correct. It is printed in the server window and saved in setup_code.txt.")
    try:
        D.set_user(body.get("username"))
        auth.create_user(db, body.get("username", ""), body.get("full_name", ""), body.get("password", ""),
                         "admin", body.get("email", ""))
    except ValueError as e:
        bad(str(e))
    auth.clear_setup_code()
    return login(body, request, response)


@app.post("/api/login")
def login(body: dict, request: Request, response: Response):
    ip = request.client.host if request.client else ""
    D.set_user((body.get("username") or "?").strip()[:40])
    token, msg = auth.login(db, body.get("username", ""), body.get("password", ""), ip,
                            request.headers.get("user-agent", ""))
    if not token:
        bad(msg, 401)
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=_secure(request),
                        max_age=auth.SESSION_HOURS * 3600, path="/")
    u = auth.session_user(db, token)
    D.set_user(u["username"])
    db.audit("login", ip)
    return {"user": auth.public(u)}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    auth.logout(db, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.post("/api/me/password")
def change_password(body: dict, u=Depends(current)):
    if not auth.verify_password(body.get("old", ""), u["password_hash"]):
        bad("Your current password is not correct.")
    try:
        auth.update_user(db, u["id"], password=body.get("new", ""))
    except ValueError as e:
        bad(str(e))
    return {"ok": True, "message": "Password changed. Please sign in again."}


# ================================================================== users (admin)
@app.get("/api/users")
def list_users(_=Depends(admin)):
    return {"users": auth.users(db), "roles": auth.ROLES}


@app.post("/api/users")
def add_user(body: dict, _=Depends(admin)):
    try:
        uid = auth.create_user(db, body.get("username", ""), body.get("full_name", ""), body.get("password", ""),
                               body.get("role", "staff"), body.get("email", ""))
    except ValueError as e:
        bad(str(e))
    return {"id": uid}


@app.put("/api/users/{uid}")
def edit_user(uid: int, body: dict, _=Depends(admin)):
    try:
        auth.update_user(db, uid, full_name=body.get("full_name"), email=body.get("email"),
                         role=body.get("role"), active=body.get("active"), password=body.get("password") or None)
    except ValueError as e:
        bad(str(e))
    return {"ok": True}


# ================================================================== reference data
@app.get("/api/meta")
def meta(_=Depends(current)):
    return dict(categories=db.categories(), doc_types=db.doc_types(), entity_types=D.ENTITY_TYPES, roles=D.ROLES,
                file_kinds=R.KINDS, draft_statuses=["Draft", "In review", "Approved"],
                mca_fields=[(k, V2.mca.FIELD_LABELS[k]) for k in D.ENTITY_MCA_COLS if k in V2.mca.FIELD_LABELS],
                ai={"enabled": ai_client.enabled(db), "client_data": ai_client.client_data_allowed(db),
                    "model": ai_client.model(db)},
                meeting_types=D.MEETING_TYPES, layouts=layout.LAYOUTS, filters=FILTER_HELP,
                variables=S.variable_dictionary(),
                entity_fields=D.ENTITY_FIELDS, person_fields=D.PERSON_FIELDS, meeting_fields=D.MEETING_FIELDS,
                studio_filters=["", "upper", "title_case", "long_date", "long_date | upper", "short_date",
                                "us_date", "inr", "rupees", "inr_words", "fy"],
                pdf={"word": exporter.word_available(), "libreoffice": bool(soffice_path())})


LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 48" width="120" height="48">'
            '<text x="60" y="31" text-anchor="middle" font-family="Segoe UI,Arial,sans-serif" font-size="26" '
            'font-weight="800" letter-spacing="1.5" fill="#2F328A">RRBP</text>'
            '<rect x="22" y="37" width="76" height="4" rx="2" fill="#5C9E30"/></svg>')


@app.get("/api/logo")
def logo():
    lp = paths.logo_path()
    if not lp:  # RRBP text mark until the real logo is uploaded in Settings
        return Response(LOGO_SVG, media_type="image/svg+xml", headers={"Cache-Control": "no-cache"})
    return FileResponse(lp, headers={"Cache-Control": "no-cache"})


@app.get("/api/dashboard")
def dashboard(_=Depends(current)):
    hist = db.history(limit=12)
    return dict(stats=db.stats(),
                recent=[dict(id=r["id"], title=r["title"], client=r["entity_name"] or "", created=r["created_at"],
                             docx=bool(r["docx_path"]), pdf=bool(r["pdf_path"])) for r in hist],
                meetings=db.upcoming_meetings(),
                review=db.q("SELECT id, title, law_ref FROM templates WHERE law_review=1 ORDER BY title"),
                pending=V2.pending_counts(), drafts=db.drafts(limit=8),
                mca=db.master_imports(status="Pending")[:8])


# ================================================================== templates
@app.get("/api/templates")
def templates(search: str = "", category: str = "", status: str = "", _=Depends(current)):
    rows = db.templates(search.strip(), category, status)
    counts = {r["category"]: r["n"] for r in db.q("SELECT category, COUNT(*) n FROM templates GROUP BY category")}
    return {"templates": [{k: r[k] for k in ("id", "title", "category", "doc_type", "status", "current_version",
                                             "law_ref", "law_review", "tags", "applies_to", "updated_at")}
                          for r in rows],
            "categories": [{"name": c, "count": counts.get(c, 0)} for c in db.categories()],
            "total": db.one("SELECT COUNT(*) c FROM templates")["c"]}


def _template_or_404(tid):
    t = db.template(tid)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@app.get("/api/templates/{tid}")
def template_detail(tid: int, _=Depends(current)):
    t = _template_or_404(tid)
    path = resolve(t["file_path"])
    try:
        variables = [dict(key=v.key, label=v.label, filters=v.filters) for v in templater.find_variables(path)]
        problems = templater.check_template(path)
    except Exception as e:
        variables, problems = [], [f"Could not read template: {e}"]
    t = {k: v for k, v in t.items() if k not in ("file_path", "body_text")}
    t["default_layout"] = db.get_setting(f"template_layout_{tid}", "letterhead")
    return dict(template=t, variables=variables, problems=problems,
                versions=[{k: v[k] for k in ("version_no", "created_at", "approved_by", "approved_on", "notes")}
                          for v in db.template_versions(tid)],
                text=(templater.plain_text(path) or "")[:20000])


META_KEYS = ("title", "category", "doc_type", "tags", "law_ref", "applies_to", "filename_pattern")


@app.put("/api/templates/{tid}")
def template_update(tid: int, body: dict, u=Depends(current)):
    t = _template_or_404(tid)
    meta_ = {k: (body.get(k) if body.get(k) is not None else t[k]) for k in META_KEYS}
    if not (meta_.get("title") or "").strip():
        bad("Title is required.")
    meta_["category"] = db.master_canonical("category", meta_.get("category"))
    meta_["doc_type"] = db.master_canonical("doc_type", meta_.get("doc_type"))
    db.update_template_meta(tid, {**meta_, "status": t["status"], "law_review": t["law_review"]})
    if body.get("default_layout") in layout.LAYOUTS:
        db.set_setting(f"template_layout_{tid}", body["default_layout"])
    return {"ok": True}


@app.post("/api/templates/{tid}/status")
def template_status(tid: int, body: dict, _=Depends(admin)):
    _template_or_404(tid)
    if body.get("status") not in ("Draft", "Approved", "Retired"):
        bad("Unknown status")
    db.set_template_status(tid, body["status"])
    return {"ok": True}


@app.post("/api/templates/{tid}/clear-flag")
def template_clear_flag(tid: int, _=Depends(admin)):
    db.exec("UPDATE templates SET law_review=0 WHERE id=?", (tid,))
    db.audit("template.review_cleared", str(tid))
    return {"ok": True}


@app.post("/api/templates/{tid}/duplicate")
def template_duplicate(tid: int, _=Depends(current)):
    t = _template_or_404(tid)
    meta_ = {k: t[k] for k in META_KEYS}
    meta_.update(title=t["title"] + " (copy)", status="Draft")
    nid = db.add_template(meta_, resolve(t["file_path"]), f"Copied from template {tid}", t.get("body_text") or "")
    return {"id": nid}


@app.delete("/api/templates/{tid}")
def template_delete(tid: int, _=Depends(admin)):
    db.delete_template(tid)
    return {"ok": True}


@app.get("/api/templates/{tid}/download")
def template_download(tid: int, version: int | None = None, _=Depends(current)):
    t = _template_or_404(tid)
    path = t["file_path"]
    if version:
        v = db.one("SELECT file_path FROM template_versions WHERE template_id=? AND version_no=?", (tid, version))
        if not v:
            raise HTTPException(404)
        path = v["file_path"]
    name = f"{S.generator.safe_name(t['title'])} (v{version or t['current_version']}).docx"
    return FileResponse(resolve(path), filename=name)


@app.post("/api/templates/{tid}/versions")
async def template_new_version(tid: int, file: UploadFile = File(...), notes: str = Form(""),
                               u=Depends(current)):
    _template_or_404(tid)
    p = await _save_upload(file, (".docx",))
    problems = templater.check_template(p)
    if problems:
        bad("Template problems: " + " | ".join(problems))
    v = db.add_version(tid, p, notes or "New version", templater.plain_text(p))
    db.set_template_status(tid, "Draft")
    return {"version": v, "message": f"Saved as version {v}. It is Draft until a partner approves it."}


@app.post("/api/templates/import")
async def template_import(file: UploadFile = File(...), meta: str = Form("{}"), u=Depends(current)):
    p = await _save_upload(file, (".docx",))
    problems = templater.check_template(p)
    if problems:
        bad("Template problems: " + " | ".join(problems))
    m = json.loads(meta or "{}")
    m = {k: (m.get(k) or "") for k in META_KEYS}
    m["title"] = m["title"] or Path(file.filename).stem
    m["category"] = db.master_canonical("category", m.get("category"))
    m["doc_type"] = db.master_canonical("doc_type", m.get("doc_type"))
    m["status"] = "Draft"
    tid = db.add_template(m, p, "Imported", templater.plain_text(p))
    return {"id": tid}


@app.post("/api/templates/flag-law")
def template_flag_law(body: dict, _=Depends(admin)):
    text = (body.get("text") or "").strip()
    if not text:
        bad("Enter the law reference text to match.")
    return {"flagged": db.flag_law_review(text)}


# ================================================================== studio
@app.post("/api/studio/analyze")
async def studio_analyze(file: UploadFile = File(None), use_sample: str = Form(""), _=Depends(current)):
    if use_sample:
        src = next(iter(paths.sub("samples").glob("*.docx")), None)
        if not src:
            bad("Sample not found")
        name = src.stem
    else:
        if not file:
            bad("Choose a file.")
        src = await _save_upload(file, (".docx", ".doc", ".rtf", ".odt", ".pdf"))
        name = Path(file.filename).stem
    try:
        doc, docx_path = open_any(src)
    except Exception as e:
        bad(f"Could not open the file: {e}")
    sid = uuid.uuid4().hex
    d = S.studio_dir()
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(docx_path, d / f"{sid}.docx")
    text = doc_text(doc)
    (d / f"{sid}.txt").write_text(text, encoding="utf-8")
    res = detector.detect(text)
    keys = sorted(set(detector.VARIABLES) | {c.key for c in res.candidates})
    return dict(session=sid, name=name, text=text, candidates=[S.cand_to_dict(c) for c in res.candidates],
                keys=keys, from_pdf=Path(src).suffix.lower() == ".pdf")


def _studio_session(sid: str) -> tuple[Path, str]:
    if not sid or not sid.isalnum():
        bad("Invalid session")
    p = S.studio_dir() / f"{sid}.docx"
    if not p.exists():
        bad("This sample session has expired. Open the sample again.")
    return p, (S.studio_dir() / f"{sid}.txt").read_text(encoding="utf-8")


@app.post("/api/studio/suggest")
def studio_suggest(body: dict, _=Depends(current)):
    text = (body.get("text") or "").strip()
    return {"key": S.suggest_key(text)}


@app.post("/api/studio/ai")
def studio_ai(body: dict, _=Depends(current)):
    if db.get_setting("ai_enabled", "0") != "1":
        bad("AI assist is switched off. A partner can turn it on in Settings.")
    _, text = _studio_session(body.get("session"))
    known = [S.cand_from_dict(c) for c in body.get("candidates") or []]
    try:
        items = ai_assist.suggest(db, text, known)
    except Exception as e:
        bad(f"AI assist failed: {e}")
    existing = {c.text for c in known}
    out = []
    for c in items:
        if c.text not in existing:
            c.count = text.count(c.text)
            out.append(S.cand_to_dict(c))
    return {"candidates": out}


@app.post("/api/studio/save")
def studio_save(body: dict, u=Depends(current)):
    src, _ = _studio_session(body.get("session"))
    cands = [S.cand_from_dict(c) for c in body.get("candidates") or []]
    acc = [c for c in cands if c.accepted and c.text.strip()]
    if any(not c.key or " " in c.key for c in acc):
        bad("Variable names cannot be blank or contain spaces. Use dots and underscores, e.g. custom.bank_name.")
    m = body.get("meta") or {}
    if not (m.get("title") or "").strip():
        bad("Title is required.")
    out = paths.sub("tmp") / f"tpl_{uuid.uuid4().hex[:8]}.docx"
    counts = templater.make_template(src, acc, out)
    problems = templater.check_template(out)
    status = "Approved" if (m.get("approve") and u["role"] == "admin") else "Draft"
    meta_ = {k: (m.get(k) or "") for k in META_KEYS}
    meta_["category"] = db.master_canonical("category", meta_.get("category"))
    meta_["doc_type"] = db.master_canonical("doc_type", meta_.get("doc_type"))
    meta_["status"] = status
    tid = db.add_template(meta_, out, f"Created from sample with {len(acc)} variables", templater.plain_text(out))
    if status == "Approved":
        db.set_template_status(tid, "Approved")
    out.unlink(missing_ok=True)
    missing = sorted({c.key for c in acc if counts.get(c.key, 0) == 0})
    return dict(id=tid, status=status, replacements=sum(counts.values()), missing=missing, problems=problems)


# ================================================================== entities, people, meetings
@app.get("/api/entities")
def entities(search: str = "", _=Depends(current)):
    return {"entities": [{k: e[k] for k in ("id", "name", "short_name", "type", "cin", "llpin")}
                         for e in db.entities(search.strip())]}


def _entity_or_404(eid):
    e = db.entity(eid)
    if not e:
        raise HTTPException(404, "Client not found")
    return e


@app.get("/api/entities/{eid}")
def entity_detail(eid: int, _=Depends(current)):
    e = _entity_or_404(eid)
    docs = db.q("SELECT id, title, created_at, layout, docx_path, pdf_path, user FROM generated "
                "WHERE entity_id=? ORDER BY id DESC LIMIT 200", (eid,))
    return dict(entity=e, people=db.entity_people(eid, False), meetings=db.meetings(eid), **V2.entity_extras(eid),
                letterheads=[l for l in db.letterheads() if l["entity_id"] == eid],
                documents=[dict(id=d["id"], title=d["title"], created=d["created_at"], layout=d["layout"],
                                user=d["user"], docx=bool(d["docx_path"]), pdf=bool(d["pdf_path"])) for d in docs])


def _clean_entity(body):
    data = {f: (str(body.get(f) or "").strip()) for f, _ in D.ENTITY_FIELDS}
    data.update({f: str(body.get(f) or "").strip() for f in D.ENTITY_MCA_COLS if f in body and f != "mca_updated_at"})
    if not data["name"]:
        bad("Name is required.")
    for k in ("cin", "pan", "tan", "gstin", "llpin"):
        data[k] = data[k].upper()
    return data


@app.post("/api/entities")
def entity_create(body: dict, _=Depends(current)):
    return {"id": db.save_entity(_clean_entity(body))}


@app.put("/api/entities/{eid}")
def entity_update(eid: int, body: dict, _=Depends(current)):
    e = _entity_or_404(eid)
    db.save_entity({**_clean_entity(body), "id": eid, "letterhead_id": e.get("letterhead_id")})
    return {"ok": True}


@app.delete("/api/entities/{eid}")
def entity_delete(eid: int, _=Depends(admin)):
    db.delete_entity(eid)
    return {"ok": True}


@app.get("/api/persons")
def persons(search: str = "", _=Depends(current)):
    return {"persons": db.persons(search.strip())[:200]}


def _person_and_link(body):
    p = {f: str((body.get("person") or {}).get(f) or "").strip() for f, _ in D.PERSON_FIELDS}
    if not p["name"]:
        bad("Name is required.")
    p["pan"] = p["pan"].upper()
    pid = (body.get("person") or {}).get("id")
    if pid:
        p["id"] = int(pid)
    lk = body.get("link") or {}
    link = {k: str(lk.get(k) or "").strip() for k in ("role", "designation", "appointment_date",
                                                     "cessation_date", "shareholding")}
    link["role"] = link["role"] or "Director"
    return p, link


@app.post("/api/entities/{eid}/people")
def person_add(eid: int, body: dict, _=Depends(current)):
    _entity_or_404(eid)
    p, link = _person_and_link(body)
    pid = db.save_person(p)
    return {"link_id": db.link_person(eid, pid, **link)}


@app.put("/api/entities/{eid}/people/{link_id}")
def person_update(eid: int, link_id: int, body: dict, _=Depends(current)):
    p, link = _person_and_link(body)
    pid = db.save_person(p)
    db.link_person(eid, pid, link_id=link_id, **link)
    return {"ok": True}


@app.delete("/api/entities/{eid}/people/{link_id}")
def person_remove(eid: int, link_id: int, _=Depends(current)):
    db.unlink_person(link_id)
    return {"ok": True}


def _clean_meeting(body):
    return {f: str(body.get(f) or "").strip() for f, _ in D.MEETING_FIELDS}


@app.post("/api/entities/{eid}/meetings")
def meeting_add(eid: int, body: dict, _=Depends(current)):
    _entity_or_404(eid)
    return {"id": db.save_meeting({**_clean_meeting(body), "entity_id": eid})}


@app.put("/api/meetings/{mid}")
def meeting_update(mid: int, body: dict, _=Depends(current)):
    m = db.one("SELECT * FROM meetings WHERE id=?", (mid,))
    if not m:
        raise HTTPException(404)
    db.save_meeting({**_clean_meeting(body), "entity_id": m["entity_id"], "id": mid})
    return {"ok": True}


@app.delete("/api/meetings/{mid}")
def meeting_delete(mid: int, _=Depends(current)):
    db.delete_meeting(mid)
    return {"ok": True}


@app.post("/api/entities/{eid}/letterhead")
async def entity_letterhead_upload(eid: int, file: UploadFile = File(...), _=Depends(current)):
    e = _entity_or_404(eid)
    p = await _save_upload(file, (".docx",))
    lid = db.add_letterhead(f"{e['name']} letterhead", p, eid, 1)
    db.exec("UPDATE entities SET letterhead_id=? WHERE id=?", (lid, eid))
    return {"id": lid}


@app.put("/api/entities/{eid}/letterhead")
def entity_letterhead_choose(eid: int, body: dict, _=Depends(current)):
    db.exec("UPDATE entities SET letterhead_id=? WHERE id=?", (body.get("letterhead_id") or None, eid))
    return {"ok": True}


# ================================================================== letterheads & packs
@app.get("/api/letterheads")
def letterheads(_=Depends(current)):
    return {"letterheads": db.letterheads()}


@app.get("/api/letterheads/{lid}/download")
def letterhead_download(lid: int, _=Depends(current)):
    lh = db.letterhead(lid)
    if not lh:
        raise HTTPException(404)
    return FileResponse(resolve(lh["file_path"]), filename=f"{S.generator.safe_name(lh['name'])}.docx")


@app.post("/api/letterheads")
async def letterhead_add(file: UploadFile = File(...), name: str = Form(""), _=Depends(admin)):
    p = await _save_upload(file, (".docx",))
    return {"id": db.add_letterhead(name or Path(file.filename).stem, p, None, 0)}


@app.post("/api/letterheads/{lid}/default")
def letterhead_default(lid: int, _=Depends(admin)):
    db.exec("UPDATE letterheads SET is_default=0 WHERE entity_id IS NULL")
    db.exec("UPDATE letterheads SET is_default=1 WHERE id=?", (lid,))
    return {"ok": True}


@app.delete("/api/letterheads/{lid}")
def letterhead_delete(lid: int, _=Depends(admin)):
    db.delete_letterhead(lid)
    db.exec("UPDATE entities SET letterhead_id=NULL WHERE letterhead_id=?", (lid,))
    return {"ok": True}


@app.get("/api/packs")
def packs(_=Depends(current)):
    return {"packs": [dict(id=p["id"], name=p["name"], template_ids=json.loads(p["template_ids"] or "[]"))
                      for p in db.packs()]}


@app.post("/api/packs")
def pack_save(body: dict, _=Depends(current)):
    name = (body.get("name") or "").strip()
    if not name:
        bad("Give the pack a name.")
    return {"id": db.save_pack(name, [int(i) for i in body.get("template_ids") or []], body.get("id"))}


@app.delete("/api/packs/{pid}")
def pack_delete(pid: int, _=Depends(current)):
    db.exec("DELETE FROM packs WHERE id=?", (pid,))
    return {"ok": True}


# ================================================================== generate
@app.post("/api/generate/form")
def gen_form(body: dict, _=Depends(current)):
    return S.build_form(db, body)


@app.post("/api/generate/preview")
def gen_preview(body: dict, _=Depends(current)):
    return {"text": S.preview(db, body)}


@app.post("/api/generate/preview-pdf")
def gen_preview_pdf(body: dict, _=Depends(current)):
    if not body.get("template_ids"):
        bad("Choose a template first.")
    try:
        pdf = S.preview_pdf(db, body)
    except RuntimeError as e:
        bad(str(e))
    return Response(pdf, media_type="application/pdf")


@app.post("/api/generate/run")
def gen_run(body: dict, _=Depends(current)):
    try:
        return S.run(db, body)
    except ValueError as e:
        bad(str(e))


@app.get("/api/download")
def download(path: str, inline: int = 0, _=Depends(current)):
    try:
        p = S.safe_output_path(db, path)
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    return FileResponse(p, filename=p.name, content_disposition_type="inline" if inline else "attachment")


@app.post("/api/download-zip")
def download_zip(body: dict, _=Depends(current)):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rp in body.get("paths") or []:
            try:
                p = S.safe_output_path(db, rp)
                z.write(p, p.name)
            except FileNotFoundError:
                continue
    name = S.generator.safe_name(body.get("name") or "RRBP DocGen documents") + ".zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ================================================================== history & audit
@app.get("/api/history")
def history(search: str = "", _=Depends(current)):
    rows = db.history(search.strip())
    return {"history": [dict(id=r["id"], created=r["created_at"], title=r["title"], client=r["entity_name"] or "",
                             version=r["version_no"], layout=r["layout"], user=r["user"],
                             docx=bool(r["docx_path"]), pdf=bool(r["pdf_path"])) for r in rows]}


def _gen_row(gid):
    r = db.one("SELECT * FROM generated WHERE id=?", (gid,))
    if not r:
        raise HTTPException(404)
    return r


@app.get("/api/history/{gid}/file/{kind}")
def history_file(gid: int, kind: str, inline: int = 0, _=Depends(current)):
    r = _gen_row(gid)
    p = r["pdf_path"] if kind == "pdf" else r["docx_path"]
    if not p or not Path(p).exists():
        raise HTTPException(404, "The file is no longer at its saved location.")
    return FileResponse(p, filename=Path(p).name, content_disposition_type="inline" if inline else "attachment")


@app.get("/api/history/{gid}/verify")
def history_verify(gid: int, _=Depends(current)):
    r = _gen_row(gid)
    p = r["pdf_path"] or r["docx_path"]
    if not p or not Path(p).exists():
        bad("File not found at its saved location.")
    return {"unchanged": exporter.sha256(Path(p)) == r["sha256"], "sha256": r["sha256"]}


@app.get("/api/history/{gid}")
def history_detail(gid: int, _=Depends(current)):
    r = _gen_row(gid)
    return dict(template_id=r["template_id"], entity_id=r["entity_id"], layout=r["layout"],
                values=S.flatten(json.loads(r["values_json"] or "{}")))


@app.get("/api/audit")
def audit(_=Depends(current)):
    return {"audit": db.audit_entries(1000)}


# ================================================================== settings (admin)
SETTING_KEYS = ("output_dir", "default_place", "pdf_engine", "preprinted_top", "preprinted_bottom",
                "pdf_size_limit_mb", "ai_enabled", "ai_model", "ai_client_data", "backup_dir", "auto_backup")


@app.get("/api/settings")
def settings(_=Depends(admin)):
    s = {k: db.get_setting(k, "") for k in SETTING_KEYS}
    s["output_dir"] = s["output_dir"] or str(paths.data_dir() / "outputs")
    s["backup_dir"] = s["backup_dir"] or str(paths.data_dir() / "backups")
    s["ai_key_set"] = bool(db.get_setting("ai_key"))
    s["ai_client_data"] = db.get_setting("ai_client_data", "1")
    s["ai_models"] = ai_client.MODELS
    s["last_backup"] = db.get_setting("last_backup", "never")
    s["data_dir"] = str(paths.data_dir())
    s["pdf"] = {"word": exporter.word_available(), "libreoffice": bool(soffice_path())}
    return s


@app.put("/api/settings")
def settings_save(body: dict, _=Depends(admin)):
    for k in SETTING_KEYS:
        if k in body and body[k] is not None:
            db.set_setting(k, str(body[k]).strip())
    if body.get("ai_key"):
        db.set_setting("ai_key", body["ai_key"].strip())
    if body.get("clear_ai_key"):
        db.set_setting("ai_key", "")
    db.audit("settings.save", "")
    return {"ok": True}


@app.post("/api/settings/logo")
async def settings_logo(file: UploadFile = File(...), _=Depends(admin)):
    p = await _save_upload(file, (".png", ".jpg", ".jpeg"))
    dest = paths.sub("branding") / "logo.png"
    try:
        from PIL import Image
        Image.open(p).convert("RGBA").save(dest)
    except Exception:
        bad("That image could not be read.")
    _rebuild_firm_lh()
    return {"ok": True}


def _rebuild_firm_lh():
    tmp = paths.sub("tmp") / "rrbp_letterhead.docx"
    layout.build_firm_letterhead(tmp)
    fl = db.one("SELECT * FROM letterheads WHERE name LIKE 'RRBP Advisors letterhead%' LIMIT 1")
    if fl:
        shutil.copy2(tmp, resolve(fl["file_path"]))
    else:
        db.add_letterhead("RRBP Advisors letterhead", tmp, None, 1)


@app.post("/api/settings/rebuild-letterhead")
def settings_rebuild(_=Depends(admin)):
    _rebuild_firm_lh()
    return {"ok": True}


@app.post("/api/backup")
def backup_now(_=Depends(admin)):
    folder = db.get_setting("backup_dir") or str(paths.data_dir() / "backups")
    try:
        out = db.backup(folder)
    except Exception as e:
        bad(f"Backup failed: {e}")
    return {"file": str(out)}


@app.get("/api/backup/download")
def backup_download(_=Depends(admin)):
    folder = paths.data_dir() / "backups"
    out = db.backup(folder)
    return FileResponse(out, filename=out.name)


def do_restore(path: Path) -> dict:
    """Restore a backup; keeps today's web accounts if the backup has none (e.g. a desktop-app backup)."""
    keep_users = db.q("SELECT * FROM users")
    try:
        info = db.restore(path)
    except ValueError:
        raise
    except Exception as e:
        bad(f"Restore failed: {e}")
    auth.init(db)
    if auth.user_count(db) == 0:
        for u in keep_users:
            cols = [k for k in u if k != "id"]
            db.exec(f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                    tuple(u[k] for k in cols))
    if not db.get_setting("web_initialised"):
        db.set_setting("output_dir", str(paths.data_dir() / "outputs"))
        db.set_setting("web_initialised", "1")
    return {"ok": True, **info, "message": "Restored. Please sign in again."}


@app.post("/api/restore")
async def restore(file: UploadFile = File(...), _=Depends(admin)):
    p = await _save_upload(file, (".zip",))
    return do_restore(p)


# ================================================================== v2.0 routes (assistant, drafts, records, MCA)
from . import routes_v2 as V2  # noqa: E402  (needs current/admin/db defined above)

app.include_router(V2.router)


# ================================================================== front-end
app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

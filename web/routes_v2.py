"""v2.0 API: AI drafting assistant, drafts library, client records, MCA master-data import, masters,
AI usage and backup management. Included into web.app (same sign-in, roles and CSRF protection)."""
from __future__ import annotations

import json
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from docgen import ai_client, drafting, exporter, mca, paths, records, templater, verify

from . import app as A
from . import service as S

router = APIRouter()
current, admin = A.current, A.admin
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def db():
    return A.db


def bad(msg, code=400):
    raise HTTPException(code, msg)


async def _save(f: UploadFile, allowed) -> Path | None:
    ext = Path(f.filename or "").suffix.lower()
    if ext not in allowed:
        return None
    d = paths.sub("tmp") / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"{uuid.uuid4().hex[:10]}{ext}"
    data = f.file.read()          # (no worker threads in the browser test copy)
    if len(data) > A.MAX_UPLOAD_MB * 1024 * 1024:
        bad(f"{f.filename} is larger than {A.MAX_UPLOAD_MB} MB.")
    out.write_bytes(data)
    return out


def _int(v):
    try:
        return int(v) if v not in (None, "", "null", "undefined") else None
    except (TypeError, ValueError):
        return None


# ================================================================== masters
@router.get("/api/masters")
def masters(_=Depends(current)):
    return {"category": db().master_list("category"), "doc_type": db().master_list("doc_type")}


@router.post("/api/masters/{kind}")
def master_add(kind: str, body: dict, _=Depends(admin)):
    if kind not in ("category", "doc_type"):
        bad("Unknown master")
    return {"id": db().master_add(kind, body.get("name"))}


@router.put("/api/masters/item/{mid}")
def master_rename(mid: int, body: dict, _=Depends(admin)):
    db().master_rename(mid, body.get("name"))
    return {"ok": True}


@router.post("/api/masters/item/{mid}/merge")
def master_merge(mid: int, body: dict, _=Depends(admin)):
    db().master_merge(mid, _int(body.get("into")))
    return {"ok": True}


@router.delete("/api/masters/item/{mid}")
def master_delete(mid: int, _=Depends(admin)):
    db().master_delete(mid)
    return {"ok": True}


# ================================================================== MCA master data
@router.post("/api/mca/upload")
async def mca_upload(file: UploadFile = File(...), entity_id: str = Form(""), _=Depends(current)):
    p = await _save(file, (".pdf",))
    if not p:
        bad("Upload the MCA master data saved as PDF.")
    parsed = mca.parse_pdf(p)
    if parsed is None:
        if not ai_client.client_data_allowed(db()):
            bad("This PDF has no readable text (it may be a scan). Switch on AI in Settings so Claude can read it, "
                "or save the MCA page again with 'Save as PDF'.")
        parsed = mca.parse_with_ai(db(), p)
        if not (parsed["fields"].get("cin") or parsed["fields"].get("llpin")):
            bad("No CIN / LLPIN could be found in this file. Is it the MCA master data page?")
    stored = db()._store(p, "mca_imports", f"{uuid.uuid4().hex[:8]}_{re.sub(r'[^A-Za-z0-9._-]+', '_', file.filename or 'mca.pdf')[-80:]}")
    p.unlink(missing_ok=True)
    r = mca.propose(db(), parsed, file.filename or "MCA master data.pdf", stored, _int(entity_id))
    r["people"] = parsed["people"]
    r["charges"] = parsed.get("charges", [])
    r["source"] = parsed.get("source")
    return r


@router.get("/api/mca/imports")
def mca_imports(status: str = "", entity_id: str = "", _=Depends(current)):
    rows = db().master_imports(_int(entity_id), status)
    for r in rows:
        r["changes"] = len(json.loads(r.pop("changes_json") or "[]"))
    return {"imports": rows}


@router.get("/api/mca/imports/{iid}")
def mca_import(iid: int, _=Depends(current)):
    r = db().master_import(iid)
    if not r:
        raise HTTPException(404, "Not found")
    parsed = json.loads(r.pop("parsed_json") or "{}")
    r["changes"] = json.loads(r.pop("changes_json") or "[]")
    r["fields"] = parsed.get("fields", {})
    r["people"] = parsed.get("people", [])
    r["charges"] = parsed.get("charges", [])
    r["labels"] = mca.FIELD_LABELS
    return r


@router.get("/api/mca/imports/{iid}/file")
def mca_import_file(iid: int, _=Depends(current)):
    r = db().master_import(iid)
    f = db().data_file(r["file_path"]) if r else None
    if not f or not f.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(f, media_type="application/pdf", filename=r["source_name"] or f.name,
                        content_disposition_type="inline")


@router.post("/api/mca/imports/{iid}/approve")
def mca_approve(iid: int, body: dict, _=Depends(admin)):
    accept = body.get("accept")
    accept = [int(x) for x in accept] if accept is not None else None
    eid = mca.apply_import(db(), iid, accept, body.get("edits") or {})
    return {"entity_id": eid}


@router.post("/api/mca/imports/{iid}/reject")
def mca_reject(iid: int, body: dict, _=Depends(admin)):
    r = db().master_import(iid)
    if not r or r["status"] != "Pending":
        bad("Only a pending upload can be rejected.")
    db().decide_master_import(iid, "Rejected", (body.get("note") or "")[:300])
    db().audit("mca.reject", str(iid))
    return {"ok": True}


# ================================================================== client records
@router.get("/api/entities/{eid}/files")
def client_files(eid: int, _=Depends(current)):
    rows = db().client_files(eid)
    for r in rows:
        r["facts"] = json.loads(r.pop("facts_json") or "{}")
    return {"files": rows, "kinds": records.KINDS}


@router.post("/api/entities/{eid}/files")
async def client_files_add(eid: int, files: list[UploadFile] = File(...), kind: str = Form(""),
                           _=Depends(current)):
    if not db().entity(eid):
        raise HTTPException(404, "Client not found")
    added, skipped, dup = [], [], []
    for f in files:
        p = await _save(f, records.ALLOWED)
        if not p:
            skipped.append(f.filename)
            continue
        name = Path(f.filename or p.name).name
        fid, new = db().add_client_file(eid, p, name, kind or guess_kind(name))
        p.unlink(missing_ok=True)
        if not new:
            dup.append(name)
            continue
        try:
            info = records.extract(db(), fid)
        except Exception as e:
            db().update_client_file(fid, extract_status="Not read", extract_note=str(e)[:200])
            info = {"status": "Not read", "note": str(e)}
        added.append({"id": fid, "name": name, "status": info["status"], "note": info.get("note", "")})
    return {"added": added, "skipped": skipped, "duplicates": dup}


def guess_kind(name: str) -> str:
    n = name.lower()
    for words, kind in ((("master", "mca"), "MCA master data"), (("pan", "aadhaar", "aadhar", "passport", "kyc"),
                        "KYC / ID proof"), (("coi", "incorporation", "moa", "aoa", "memorandum", "articles"),
                                             "Incorporation documents (COI / MoA / AoA)"),
                        (("resolution", "ctc"), "Board / general resolution"), (("minutes",), "Minutes"),
                        (("register",), "Statutory register"), (("balance", "financial", "audit"), "Financial statements"),
                        (("agreement", "deed"), "Agreement"), (("letter",), "Letter / correspondence"),
                        (("licence", "license", "approval", "registration", "certificate"),
                         "Regulatory approval / licence")):
        if any(w in n for w in words):
            return kind
    return "Other"


def _file_or_404(fid):
    r = db().client_file(fid)
    if not r:
        raise HTTPException(404, "File not found")
    return r


@router.get("/api/files/{fid}")
def client_file(fid: int, _=Depends(current)):
    r = _file_or_404(fid)
    r["facts"] = json.loads(r.pop("facts_json") or "{}")
    r["text"] = (r.pop("text_content") or "")[:20000]
    return r


@router.get("/api/files/{fid}/download")
def client_file_download(fid: int, inline: int = 0, _=Depends(current)):
    r = _file_or_404(fid)
    f = db().data_file(r["file_path"])
    if not f or not f.exists():
        raise HTTPException(404, "File missing")
    return FileResponse(f, media_type=ai_client.guess_mime(f), filename=r["filename"] or f.name,
                        content_disposition_type="inline" if inline else "attachment")


@router.put("/api/files/{fid}")
def client_file_update(fid: int, body: dict, _=Depends(current)):
    _file_or_404(fid)
    kind = body.get("kind")
    if kind and kind not in records.KINDS:
        bad("Unknown document kind")
    db().update_client_file(fid, kind=kind, title=(body.get("title") or "")[:200] or None)
    return {"ok": True}


@router.post("/api/files/{fid}/read")
def client_file_read(fid: int, body: dict, _=Depends(current)):
    _file_or_404(fid)
    return records.extract(db(), fid, use_ai=bool(body.get("ai")))


@router.delete("/api/files/{fid}")
def client_file_delete(fid: int, _=Depends(current)):
    _file_or_404(fid)
    db().delete_client_file(fid)
    return {"ok": True}


# ================================================================== assistant & drafts
@router.post("/api/assistant/draft")
async def assistant_draft(instruction: str = Form(""), entity_id: str = Form(""), template_id: str = Form(""),
                          layout: str = Form("letterhead"), files: list[UploadFile] = File(None),
                          _=Depends(current)):
    eid = _int(entity_id)
    if not eid:
        e = drafting.find_entity(db(), instruction)
        eid = e["id"] if e else None
    file_ids, skipped = [], []
    for f in files or []:
        if not eid:
            bad("Choose the client so the attached files can be filed in its records.")
        p = await _save(f, records.ALLOWED)
        if not p:
            skipped.append(f.filename)
            continue
        fid, _new = db().add_client_file(eid, p, Path(f.filename).name, guess_kind(f.filename or ""))
        p.unlink(missing_ok=True)
        file_ids.append(fid)
    lay = layout if layout in ("letterhead", "firm", "plain", "preprinted") else "letterhead"
    r = drafting.create(db(), instruction, eid, _int(template_id), lay, file_ids)
    if ai_client.client_data_allowed(db()) or not ai_client.enabled(db()):
        try:
            verify.run(db(), r["draft_id"])
        except Exception as ex:
            db().audit("verify.failed", f"{r['draft_id']}: {ex}")
    return {"draft_id": r["draft_id"], "warnings": r.get("warnings", []), "notes": r.get("notes", []),
            "skipped": skipped}


@router.get("/api/drafts")
def drafts(search: str = "", status: str = "", entity_id: str = "", _=Depends(current)):
    rows = db().drafts(search.strip(), status, _int(entity_id))
    for r in rows:
        m = json.loads(r.pop("missing_json") or "[]")
        c = json.loads(r.pop("checks_json") or "{}")
        r["missing"] = len(m)
        r["errors"] = c.get("errors")
        r["warnings"] = c.get("warnings")
    counts = {r["status"]: r["c"] for r in db().q("SELECT status, COUNT(*) c FROM drafts GROUP BY status")}
    return {"drafts": rows, "counts": counts}


def _draft_or_404(did):
    d = db().draft(did)
    if not d:
        raise HTTPException(404, "Draft not found")
    return d


def _fields(d) -> list[dict]:
    if d["mode"] != "template" or not d.get("template_id") or not db().template(d["template_id"]):
        return []
    values = json.loads(d.get("values_json") or "{}")
    ctx = drafting.build_ctx(db(), d, values)
    missing = {m["key"] for m in json.loads(d.get("missing_json") or "[]")}
    groups = []
    order = {g: i for i, g in enumerate(S.GROUP_ORDER)}
    for f in sorted(drafting.template_fields(db(), d["template_id"]),
                    key=lambda f: order.get({"Doc": "Document"}.get(f["group"], f["group"]), 99)):
        key = f["key"]
        val = templater.get_path(ctx, key)
        g = {"Doc": "Document"}.get(f["group"], f["group"])
        typ = "date" if drafting._is_date_key(key, f["filters"]) else (
            "long" if any(h in key for h in S.LONG_HINTS) else "text")
        item = dict(key=key, label=f["label"], type=typ, value="" if val is None else str(val),
                    source="entered" if key in values else ("master" if key.split(".")[0] in
                                                            ("entity", "signatory", "meeting") or key.startswith("person")
                                                            else ""),
                    missing=key in missing)
        if not groups or groups[-1]["name"] != g:
            groups.append({"name": g, "fields": []})
        groups[-1]["fields"].append(item)
    return groups


@router.get("/api/drafts/{did}")
def draft_detail(did: int, _=Depends(current)):
    d = _draft_or_404(did)
    out = {k: d[k] for k in ("id", "title", "status", "mode", "entity_id", "entity_name", "template_id",
                             "template_title", "template_version", "instruction", "layout", "meeting_id",
                             "signatory_link_id", "current_rev", "created_by", "created_at", "updated_at",
                             "approved_by", "approved_at", "generated_id")}
    out["notes"] = json.loads(d.get("notes") or "{}")
    out["missing"] = json.loads(d.get("missing_json") or "[]")
    out["checks"] = json.loads(d.get("checks_json") or "null")
    out["body"] = json.loads(d.get("body_json") or "null")
    out["fields"] = _fields(d)
    out["revisions"] = db().revisions(did)
    out["people"] = [dict(link_id=p["link_id"], name=p["name"], role=p["role"]) for p in
                     db().entity_people(d["entity_id"])] if d.get("entity_id") else []
    out["meetings"] = db().meetings(d["entity_id"]) if d.get("entity_id") else []
    out["final"] = {"docx": S.rel(db(), d.get("final_docx")), "pdf": S.rel(db(), d.get("final_pdf"))}
    rev = db().revision(did)
    try:
        from docgen.docxutil import doc_text, open_any
        out["text"] = doc_text(open_any(db().data_file(rev["docx_path"]))[0]) if rev else ""
    except Exception:
        out["text"] = ""
    out["ai"] = {"enabled": ai_client.enabled(db()), "client_data": ai_client.client_data_allowed(db())}
    return out


def _editable(d):
    if d["status"] == "Approved":
        bad("This draft is approved. Reopen it first to make changes.")


@router.put("/api/drafts/{did}")
def draft_update(did: int, body: dict, _=Depends(current)):
    d = _draft_or_404(did)
    _editable(d)
    meta = {}
    if body.get("title") is not None:
        t = str(body["title"]).strip()
        if not t:
            bad("Title is required.")
        meta["title"] = t[:200]
    if body.get("layout") in ("letterhead", "firm", "plain", "preprinted"):
        meta["layout"] = body["layout"]
    if "entity_id" in body:
        meta["entity_id"] = _int(body["entity_id"])
    for k in ("meeting_id", "signatory_link_id"):
        if k in body:
            meta[k] = _int(body[k])
    values = body.get("values")
    if isinstance(values, dict):
        values = {k: ("" if v is None else str(v)) for k, v in values.items()
                  if isinstance(k, str) and not k.startswith(("entity.", "firm."))}
    r = drafting.update_values(db(), did, values, **meta, note=(body.get("note") or "Edited"))
    return r


@router.post("/api/drafts/{did}/revise")
def draft_revise(did: int, body: dict, _=Depends(current)):
    _draft_or_404(did)
    ins = (body.get("instruction") or "").strip()
    if len(ins) < 3:
        bad("Describe the change you want.")
    return drafting.revise(db(), did, ins)


@router.post("/api/drafts/{did}/upload")
async def draft_upload(did: int, file: UploadFile = File(...), note: str = Form(""), _=Depends(current)):
    _draft_or_404(did)
    p = await _save(file, (".docx",))
    if not p:
        bad("Upload the edited Word (.docx) file.")
    rev = drafting.upload_revision(db(), did, p, note)
    p.unlink(missing_ok=True)
    return {"rev": rev}


@router.post("/api/drafts/{did}/restore")
def draft_restore(did: int, body: dict, _=Depends(current)):
    d = _draft_or_404(did)
    _editable(d)
    return {"rev": drafting.restore_revision(db(), did, _int(body.get("rev")))}


@router.post("/api/drafts/{did}/verify")
def draft_verify(did: int, body: dict, _=Depends(current)):
    _draft_or_404(did)
    ai = body.get("ai")
    return verify.run(db(), did, None if ai is None else bool(ai))


@router.post("/api/drafts/{did}/status")
def draft_status(did: int, body: dict, _=Depends(current)):
    d = _draft_or_404(did)
    st = body.get("status")
    if st not in ("Draft", "In review"):
        bad("Unknown status")
    _editable(d)
    db().update_draft(did, status=st)
    db().audit("draft.status", f"{did} -> {st}")
    return {"ok": True}


@router.post("/api/drafts/{did}/approve")
def draft_approve(did: int, body: dict, _=Depends(admin)):
    _draft_or_404(did)
    r = drafting.finalize(db(), did, body.get("overrides") or {}, S.output_root(db()))
    return {"docx": S.rel(db(), r["docx"]), "pdf": S.rel(db(), r["pdf"]), "warnings": r["warnings"],
            "generated_id": r["generated_id"]}


@router.post("/api/drafts/{did}/reopen")
def draft_reopen(did: int, _=Depends(admin)):
    _draft_or_404(did)
    drafting.reopen(db(), did)
    return {"ok": True}


@router.get("/api/drafts/{did}/file")
def draft_file(did: int, kind: str = "docx", rev: str = "", inline: int = 0, _=Depends(current)):
    d = _draft_or_404(did)
    name = drafting.generator.safe_name(d["title"])
    if d["status"] == "Approved" and not rev:
        src = d.get("final_pdf") if kind == "pdf" else d.get("final_docx")
        if src and Path(src).exists():
            return FileResponse(src, media_type="application/pdf" if kind == "pdf" else DOCX,
                                filename=f"{name}.{kind}", content_disposition_type="inline" if inline else "attachment")
    r = db().revision(did, _int(rev))
    if not r:
        raise HTTPException(404, "No document yet")
    f = db().data_file(r["docx_path"])
    if kind == "pdf":
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d.pdf"
            exporter.to_pdf(f, out, False, db().get_setting("pdf_engine", "auto"))
            if d["status"] != "Approved":
                exporter.watermark_pdf(out, "DRAFT")
            return Response(out.read_bytes(), media_type="application/pdf", headers={
                "content-disposition": f'{"inline" if inline else "attachment"}; filename="{name}.pdf"'})
    return FileResponse(f, media_type=DOCX, filename=f"{name} (r{r['rev']}).docx",
                        content_disposition_type="inline" if inline else "attachment")


@router.delete("/api/drafts/{did}")
def draft_delete(did: int, u=Depends(current)):
    d = _draft_or_404(did)
    if d["status"] == "Approved" and u["role"] != "admin":
        bad("Only a partner can delete an approved draft.", 403)
    if u["role"] != "admin" and d["created_by"] != u["username"]:
        bad("Only the person who created this draft or a partner can delete it.", 403)
    db().delete_draft(did)
    return {"ok": True}


# ================================================================== AI usage, backups
@router.get("/api/ai/usage")
def ai_usage(since: str = "", _=Depends(admin)):
    return ai_client.usage_report(db(), since or None)


def _backup_dir() -> Path:
    return Path(db().get_setting("backup_dir") or (paths.data_dir() / "backups"))


@router.get("/api/backups")
def backups(_=Depends(admin)):
    out = []
    for d in {_backup_dir(), paths.data_dir() / "backups"}:
        if d.exists():
            for f in d.glob("RRBP_DocGen_*.zip"):
                out.append({"name": f.name, "size": f.stat().st_size, "folder": str(d),
                            "kind": "safety copy" if "before-restore" in f.name else "backup"})
    out.sort(key=lambda x: x["name"].split("_")[-2:], reverse=True)
    return {"backups": out, "last_backup": db().get_setting("last_backup", "never"),
            "auto": db().get_setting("auto_backup", "1") == "1"}


def _backup_path(name: str) -> Path:
    if not re.fullmatch(r"RRBP_DocGen_[A-Za-z-]+_\d{8}_\d{6}\.zip", name or ""):
        bad("Unknown backup")
    for d in (_backup_dir(), paths.data_dir() / "backups"):
        if (d / name).exists():
            return d / name
    raise HTTPException(404, "Backup not found")


@router.get("/api/backups/{name}/download")
def backup_file(name: str, _=Depends(admin)):
    f = _backup_path(name)
    return FileResponse(f, media_type="application/zip", filename=f.name)


@router.post("/api/backups/{name}/restore")
def backup_restore(name: str, _=Depends(admin)):
    return A.do_restore(_backup_path(name))


@router.post("/api/restore/check")
async def restore_check(file: UploadFile = File(...), _=Depends(admin)):
    p = await _save(file, (".zip",))
    if not p:
        bad("Choose a backup .zip file.")
    try:
        return db().inspect_backup(p)
    finally:
        p.unlink(missing_ok=True)


# ================================================================== summary for dashboard / client page
def entity_extras(eid: int) -> dict:
    return {"files": len(db().client_files(eid)), "drafts": db().drafts(entity_id=eid, limit=100),
            "imports": db().master_imports(eid)}


def pending_counts() -> dict:
    q = db().one
    return {"in_review": q("SELECT COUNT(*) c FROM drafts WHERE status='In review'")["c"],
            "open_drafts": q("SELECT COUNT(*) c FROM drafts WHERE status IN ('Draft','In review')")["c"],
            "mca_pending": q("SELECT COUNT(*) c FROM master_imports WHERE status='Pending'")["c"]}

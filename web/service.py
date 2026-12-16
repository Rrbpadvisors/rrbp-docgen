"""Web-side business logic on top of the shared docgen engine (same engine as the desktop app)."""
from __future__ import annotations

import copy
import dataclasses
import json
import tempfile
from pathlib import Path

from docgen import detector, exporter, generator, layout, paths, templater
from docgen.db import DIRECTOR_ROLES, ENTITY_FIELDS, MEETING_FIELDS, PERSON_FIELDS
from docgen.detector import Candidate, VARIABLES
from docgen.docxutil import resolve

MASTER_ROOTS = ("entity", "meeting", "signatory", "doc")
LONG_HINTS = ("address", "office", "detail", "paragraph", "body", "scope", "agenda", "submission", "purpose",
              "enclosures", "instructions", "description")
GROUP_ORDER = ["Entity", "Meeting", "Signatory", "People", "Document", "Other details"]
LIST_KEYS = ("directors", "people", "kmp", "partners")


# ------------------------------------------------------------------ output root & safe paths
def output_root(db) -> Path:
    root = Path(db.get_setting("output_dir") or (paths.data_dir() / "outputs"))
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def rel(db, p) -> str | None:
    if not p:
        return None
    try:
        return Path(p).resolve().relative_to(output_root(db)).as_posix()
    except ValueError:
        return None


def safe_output_path(db, relpath: str) -> Path:
    root = output_root(db)
    p = (root / relpath).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise FileNotFoundError(relpath)
    return p


# ------------------------------------------------------------------ candidates (studio)
def cand_to_dict(c: Candidate) -> dict:
    d = dataclasses.asdict(c)
    d["label"] = c.label
    d["expression"] = c.expression
    return d


def cand_from_dict(d: dict) -> Candidate:
    fields = {f.name for f in dataclasses.fields(Candidate)}
    c = Candidate(**{k: v for k, v in d.items() if k in fields})
    c.key = (c.key or "").strip()
    c.filter = (c.filter or "").strip()
    return c


def studio_dir() -> Path:
    return paths.sub("tmp") / "studio"


# ------------------------------------------------------------------ generate form
def _field_type(v) -> str:
    if v.key.endswith("gender"):
        return "gender"
    if v.key.endswith("date") or v.key.endswith("_date") or any("date" in f for f in v.filters):
        return "date"
    if any(h in v.key for h in LONG_HINTS):
        return "long"
    return "text"


def template_vars(db, template_ids):
    seen, out = set(), []
    for tid in template_ids:
        t = db.template(tid)
        if not t:
            continue
        for v in templater.find_variables(resolve(t["file_path"])):
            if v.key not in seen:
                seen.add(v.key)
                out.append(v)
    return out


def _int(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def normalise(p: dict) -> dict:
    """IDs arrive from the browser as numbers or strings; make them ints."""
    for k in ("entity_id", "meeting_id", "signatory_link_id"):
        p[k] = _int(p.get(k))
    for k in ("director_ids", "person_link_ids", "template_ids"):
        p[k] = [i for i in (_int(x) for x in (p.get(k) or [])) if i is not None]
    return p


def ctx_for(db, p: dict, overrides=None):
    normalise(p)
    dir_ids = None if p.get("mode") == "batch" else p.get("director_ids")
    return templater.build_context(db, p.get("entity_id"), p.get("meeting_id"), p.get("signatory_link_id"),
                                   overrides, dir_ids)


def build_form(db, p: dict) -> dict:
    ids = [int(i) for i in p.get("template_ids") or []]
    ctx = ctx_for(db, p)
    fields, lists = [], set()
    for v in template_vars(db, ids):
        if "[]" in v.key or v.key in LIST_KEYS:
            lists.add(v.key.split("[")[0])
            continue
        if v.key.startswith(("loop.", "firm.")):
            continue
        val = templater.get_path(ctx, v.key)
        fields.append(dict(key=v.key, label=v.label, group={"Doc": "Document"}.get(v.group, v.group), type=_field_type(v),
                           value="" if val is None else str(val),
                           from_master=v.key.split(".")[0] in MASTER_ROOTS or v.key.startswith("person")))
    order = {g: i for i, g in enumerate(GROUP_ORDER)}
    groups = []
    for f in sorted(fields, key=lambda f: order.get(f["group"], 99)):
        if not groups or groups[-1]["name"] != f["group"]:
            groups.append({"name": f["group"], "fields": []})
        groups[-1]["fields"].append(f)
    titles = [db.template(i)["title"] for i in ids if db.template(i)]
    people = []
    if p.get("entity_id"):
        for x in db.entity_people(p["entity_id"]):
            people.append(dict(link_id=x["link_id"], name=x["name"], role=x["role"],
                               designation=x["designation"] or x["role"],
                               is_director=x["role"] in DIRECTOR_ROLES or x["role"] == "Designated Partner"))
    return dict(groups=groups, lists=sorted(lists), titles=titles, directors=len(ctx.get("directors", [])),
                people=people)


def _batch_people(ctx, p):
    ids = set(p.get("person_link_ids") or [])
    return [x for x in ctx.get("people", []) if x.get("link_id") in ids]


def preview(db, p: dict) -> str:
    ids = [int(i) for i in p.get("template_ids") or []]
    if not ids:
        return ""
    ctx = ctx_for(db, p, p.get("values") or {})
    if p.get("mode") == "batch":
        ppl = _batch_people(ctx, p)
        if ppl:
            ctx["signatory"] = ppl[0]
            ctx["person1"] = ppl[0]
    return generator.preview_text(db, ids[0], ctx)


def options(p: dict) -> generator.GenOptions:
    o = p.get("options") or {}
    return generator.GenOptions(layout=o.get("layout", "letterhead"), make_docx=bool(o.get("docx", True)),
                                make_pdf=bool(o.get("pdf", True)), pdfa=bool(o.get("pdfa")),
                                draft=bool(o.get("draft")), page_numbers=bool(o.get("page_numbers")))


def preview_docx(db, p: dict, out: Path) -> Path:
    """Render the first document of the request, with its layout, to `out` (not logged)."""
    ids = [int(i) for i in p.get("template_ids") or []]
    ctx = ctx_for(db, p, p.get("values") or {})
    if p.get("mode") == "batch":
        ppl = _batch_people(ctx, p)
        if ppl:
            ctx["signatory"] = ppl[0]
    t = db.template(ids[0])
    o = options(p)
    with tempfile.TemporaryDirectory() as td:
        laid = Path(td) / "l.docx"
        lh = generator.letterhead_for(db, o, p.get("entity_id")) if o.layout in ("letterhead", "firm") else None
        lay = o.layout if (lh or o.layout in ("plain", "preprinted")) else "plain"
        layout.apply_layout(resolve(t["file_path"]), laid, lay, lh, o.page_numbers,
                            float(db.get_setting("preprinted_top", "1.9")),
                            float(db.get_setting("preprinted_bottom", "1.2")))
        templater.render(laid, ctx, out)
    return out


def preview_pdf(db, p: dict) -> bytes:
    """Render the first document of the request to a temporary PDF (not logged, PREVIEW watermark)."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        preview_docx(db, p, td / "r.docx")
        exporter.to_pdf(td / "r.docx", td / "r.pdf", False, db.get_setting("pdf_engine", "auto"))
        exporter.watermark_pdf(td / "r.pdf", "PREVIEW")
        return (td / "r.pdf").read_bytes()


def save_back(db, p: dict, ctx: dict):
    dirty = set(p.get("dirty") or [])
    vals = p.get("values") or {}
    eid, mid = p.get("entity_id"), p.get("meeting_id")
    changed = []
    if eid:
        cols = {f for f, _ in ENTITY_FIELDS}
        upd = {k.split(".", 1)[1]: v for k, v in vals.items()
               if k.startswith("entity.") and k in dirty and k.split(".", 1)[1] in cols}
        if upd:
            db.save_entity({**db.entity(eid), **upd})
            changed.append("client")
    if mid:
        cols = {f for f, _ in MEETING_FIELDS}
        upd = {k.split(".", 1)[1]: v for k, v in vals.items()
               if k.startswith("meeting.") and k in dirty and k.split(".", 1)[1] in cols}
        if upd:
            row = db.one("SELECT * FROM meetings WHERE id=?", (mid,))
            db.save_meeting({**row, **upd})
            changed.append("meeting")
    sig = ctx.get("signatory") or {}
    if eid and sig.get("link_id"):
        person = next((x for x in db.entity_people(eid, False) if x["link_id"] == sig["link_id"]), None)
        cols = {f for f, _ in PERSON_FIELDS}
        upd = {k.split(".", 1)[1]: v for k, v in vals.items()
               if k.startswith("signatory.") and k in dirty and k.split(".", 1)[1] in cols}
        if person and upd:
            db.save_person({**{k: person.get(k) for k in cols}, "id": person["id"], **upd})
            changed.append("signatory")
    return changed


def run(db, p: dict) -> dict:
    ids = [int(i) for i in p.get("template_ids") or []]
    if not ids:
        raise ValueError("Choose a template first.")
    for tid in ids:
        t = db.template(tid)
        if not t or t["status"] != "Approved":
            raise ValueError("Only approved templates can be used to generate documents.")
    o = options(p)
    if not (o.make_docx or o.make_pdf):
        raise ValueError("Tick Word and/or PDF.")
    o.out_dir = output_root(db)
    ctx = ctx_for(db, p, p.get("values") or {})
    changed = save_back(db, p, ctx) if p.get("save_back") else []
    eid = p.get("entity_id")
    mode = p.get("mode", "single")
    if mode == "batch":
        people = _batch_people(ctx, p)
        if not people:
            raise ValueError("Tick at least one person.")
        results, combo = generator.generate_batch(db, ids[0], ctx, people, o, eid)
    elif mode == "pack":
        results, combo = generator.generate_pack(db, ids, ctx, o, eid, p.get("pack_name") or "Pack")
    else:
        results, combo = [generator.generate(db, ids[0], ctx, o, eid)], None
    return dict(results=[dict(id=r.log_id, title=r.title, docx=rel(db, r.docx), pdf=rel(db, r.pdf),
                              warnings=r.warnings) for r in results],
                combined=rel(db, combo), saved_back=changed)


def flatten(d: dict) -> dict:
    out = {}
    for ns, vals in (d or {}).items():
        if isinstance(vals, dict):
            for k, v in vals.items():
                if isinstance(v, (str, int, float)) and k not in ("id", "entity_id", "link_id", "created_at"):
                    out[f"{ns}.{k}"] = str(v)
    return out


def variable_dictionary():
    return [dict(key=k, label=v[0], group=v[1]) for k, v in VARIABLES.items()]


def suggest_key(text):
    return detector.suggest_key(text)


def dumps(o):
    return json.dumps(o, default=str)


def deepcopy(o):
    return copy.deepcopy(o)

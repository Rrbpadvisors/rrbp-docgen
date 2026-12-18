"""Orchestrates one generation: layout -> render -> save DOCX -> PDF -> log."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import exporter, layout, paths, templater
from .docxutil import resolve
from .formatters import fy


@dataclass
class GenOptions:
    layout: str = "letterhead"          # letterhead | firm | preprinted | plain
    letterhead_id: int | None = None
    make_docx: bool = True
    make_pdf: bool = True
    pdfa: bool = False
    draft: bool = False
    page_numbers: bool = False
    out_dir: Path | None = None


@dataclass
class GenResult:
    title: str
    docx: Path | None = None
    pdf: Path | None = None
    warnings: list[str] = field(default_factory=list)
    log_id: int | None = None


def safe_name(s: str, limit=120) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", str(s)).strip(" .-")
    return re.sub(r"\s+", " ", s)[:limit] or "document"


def letterhead_for(db, opts: GenOptions, entity_id) -> Path | None:
    lh = None
    if opts.letterhead_id:
        lh = db.letterhead(opts.letterhead_id)
    elif opts.layout == "firm":
        lh = db.firm_letterhead()
    elif opts.layout == "letterhead" and entity_id:
        e = db.entity(entity_id)
        if e and e.get("letterhead_id"):
            lh = db.letterhead(e["letterhead_id"])
        if not lh:
            lh = db.one("SELECT * FROM letterheads WHERE entity_id=? ORDER BY is_default DESC LIMIT 1",
                        (entity_id,))
        if not lh:
            lh = db.one("SELECT * FROM letterheads WHERE name LIKE 'Generic client%' LIMIT 1")
    return resolve(lh["file_path"]) if lh else None


def output_folder(db, ctx: dict, template: dict, opts: GenOptions) -> Path:
    root = Path(opts.out_dir or db.get_setting("output_dir") or paths.default_output_dir())
    ent = ctx.get("entity") or {}
    who = safe_name(ent.get("short_name") or ent.get("name") or "General")
    folder = root / who / f"FY {fy((ctx.get('doc') or {}).get('date'))}" / safe_name(template.get("category") or "Other")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def file_stem(template: dict, ctx: dict) -> str:
    pattern = template.get("filename_pattern") or \
        "{{ doc.date | iso }}_{{ entity.short_name or entity.name }}_" + template["title"]
    return safe_name(templater.render_string(pattern, ctx))


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while True:
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
        i += 1


def generate(db, template_id: int, ctx: dict, opts: GenOptions, entity_id=None,
             title_suffix: str = "", stem_suffix: str = "") -> GenResult:
    t = db.template(template_id)
    if not t:
        raise ValueError("Template not found")
    src = resolve(t["file_path"])
    res = GenResult(title=t["title"] + title_suffix)
    folder = output_folder(db, ctx, t, opts)
    stem = file_stem(t, ctx) + stem_suffix
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        laid = td / "laid.docx"
        lh = letterhead_for(db, opts, entity_id) if opts.layout in ("letterhead", "firm") else None
        if opts.layout in ("letterhead", "firm") and not lh:
            res.warnings.append("No letterhead found - generated on plain layout.")
        layout.apply_layout(src, laid, opts.layout if lh or opts.layout in ("plain", "preprinted") else "plain",
                            lh, opts.page_numbers,
                            db.num_setting("preprinted_top", 1.9),
                            db.num_setting("preprinted_bottom", 1.2))
        rendered = td / "rendered.docx"
        templater.render(laid, ctx, rendered)
        if templater.BLANK in templater.plain_text(rendered):
            res.warnings.append("Some fields were empty and appear as blank lines (________).")
        final_docx = unique(folder / f"{stem}.docx")
        shutil.copy2(rendered, final_docx)
        if opts.make_pdf:
            pdf = unique(folder / f"{stem}.pdf")
            try:
                exporter.to_pdf(final_docx, pdf, opts.pdfa, db.get_setting("pdf_engine", "auto"))
                if opts.draft:
                    exporter.watermark_pdf(pdf)
                res.pdf = pdf
            except Exception as e:
                res.warnings.append(str(e))
        if opts.make_docx:
            res.docx = final_docx
        else:
            final_docx.unlink(missing_ok=True)
    limit_mb = db.num_setting("pdf_size_limit_mb", 0)
    if res.pdf and limit_mb and res.pdf.stat().st_size > limit_mb * 1024 * 1024:
        res.warnings.append(f"PDF is larger than the {limit_mb:g} MB limit set in Settings.")
    values = {k: v for k, v in ctx.items() if k in ("entity", "meeting", "signatory", "doc", "custom")}
    res.log_id = db.log_generation(
        template_id=template_id, version_no=t["current_version"], entity_id=entity_id, title=res.title,
        values_json=json.dumps(values, default=str), layout=opts.layout,
        docx_path=str(res.docx or ""), pdf_path=str(res.pdf or ""),
        sha256=exporter.sha256(res.pdf) if res.pdf else (exporter.sha256(res.docx) if res.docx else ""))
    return res


def generate_batch(db, template_id: int, base_ctx: dict, people: list[dict], opts: GenOptions,
                   entity_id=None, combined=True) -> tuple[list[GenResult], Path | None]:
    """One document per person (person becomes the signatory / addressee)."""
    import copy
    results = []
    for p in people:
        ctx = copy.deepcopy(base_ctx)
        ctx["signatory"] = p
        ctx["person1"] = p
        results.append(generate(db, template_id, ctx, opts, entity_id, f" - {p.get('name')}",
                                f"_{safe_name(p.get('name', ''), 40)}"))
    combo = None
    pdfs = [(r.title, r.pdf) for r in results if r.pdf]
    if combined and len(pdfs) > 1:
        combo = unique(pdfs[0][1].parent / f"{safe_name(results[0].title.split(' - ')[0])}_combined.pdf")
        exporter.combine_pdfs(pdfs, combo)
    return results, combo


def generate_pack(db, template_ids: list[int], ctx: dict, opts: GenOptions, entity_id=None,
                  pack_name="Pack") -> tuple[list[GenResult], Path | None]:
    results = [generate(db, tid, ctx, opts, entity_id) for tid in template_ids]
    combo = None
    pdfs = [(r.title, r.pdf) for r in results if r.pdf]
    if len(pdfs) > 1:
        combo = unique(pdfs[0][1].parent / f"{safe_name(pack_name)}_combined.pdf")
        exporter.combine_pdfs(pdfs, combo)
    return results, combo


def preview_text(db, template_id: int, ctx: dict) -> str:
    """Fast plain-text preview of the rendered body (no layout, no PDF)."""
    t = db.template(template_id)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "p.docx"
        try:
            templater.render(resolve(t["file_path"]), ctx, out)
            return templater.plain_text(out)
        except Exception as e:
            return f"[Preview error: {e}]"


def render_docx(db, template_id: int, ctx: dict, layout_mode: str, entity_id, out: Path,
                page_numbers=False) -> tuple[Path, list[str]]:
    """Template + data + layout (letterhead / firm / plain / pre-printed) -> one Word file. Not logged."""
    t = db.template(template_id)
    if not t:
        raise ValueError("Template not found")
    warnings = []
    opts = GenOptions(layout=layout_mode)
    with tempfile.TemporaryDirectory() as td:
        laid = Path(td) / "l.docx"
        lh = letterhead_for(db, opts, entity_id) if layout_mode in ("letterhead", "firm") else None
        if layout_mode in ("letterhead", "firm") and not lh:
            warnings.append("No letterhead found - plain layout used.")
        lay = layout_mode if (lh or layout_mode in ("plain", "preprinted")) else "plain"
        layout.apply_layout(resolve(t["file_path"]), laid, lay, lh, page_numbers,
                            db.num_setting("preprinted_top", 1.9),
                            db.num_setting("preprinted_bottom", 1.2))
        templater.render(laid, ctx, out)
    return out, warnings


def apply_layout_to(db, body_docx: Path, layout_mode: str, entity_id, out: Path) -> tuple[Path, list[str]]:
    """Put a ready-made body (e.g. an AI draft) on the client / firm letterhead."""
    warnings = []
    opts = GenOptions(layout=layout_mode)
    lh = letterhead_for(db, opts, entity_id) if layout_mode in ("letterhead", "firm") else None
    if layout_mode in ("letterhead", "firm") and not lh:
        warnings.append("No letterhead found - plain layout used.")
    lay = layout_mode if (lh or layout_mode in ("plain", "preprinted")) else "plain"
    layout.apply_layout(body_docx, out, lay, lh, False, db.num_setting("preprinted_top", 1.9),
                        db.num_setting("preprinted_bottom", 1.2))
    # the generic client letterhead carries {{ entity.* }} fields - fill them
    if lh:
        ctx = templater.build_context(db, entity_id)
        tmp = out.with_suffix(".lh.docx")
        templater.render(out, ctx, tmp)
        tmp.replace(out)
    return out, warnings

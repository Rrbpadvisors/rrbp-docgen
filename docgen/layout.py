"""Page layout: client letterhead, RRBP letterhead, pre-printed stationery, or plain.

A letterhead is any .docx whose header/footer you want. Its body is ignored.
Header/footer text may itself contain variables, e.g. {{ entity.name | upper }},
so one generic shell can serve every client without a designed letterhead.
"""
from __future__ import annotations

import copy
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION_START  # noqa: F401
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor
from docxcompose.composer import Composer

from . import FIRM_EMAIL, FIRM_NAME, FIRM_OFFICES, FIRM_WEBSITE, paths

LAYOUTS = {
    "letterhead": "Client letterhead",
    "firm": "RRBP letterhead",
    "preprinted": "Pre-printed paper",
    "plain": "Plain",
}

NAVY = RGBColor(0x2F, 0x32, 0x8A)
GREEN = RGBColor(0x5C, 0x9E, 0x30)


def _clear_part(part):
    el = part._element
    for child in list(el):
        el.remove(child)
    el.append(OxmlElement("w:p"))


def _strip_headers(doc):
    for s in doc.sections:
        s.different_first_page_header_footer = False
        for part in (s.header, s.footer, s.first_page_header, s.first_page_footer,
                     s.even_page_header, s.even_page_footer):
            try:
                part.is_linked_to_previous = False
                _clear_part(part)
            except Exception:
                pass


def _set_margins(doc, top=1.0, bottom=1.0, left=1.0, right=1.0):
    for s in doc.sections:
        s.top_margin, s.bottom_margin = Inches(top), Inches(bottom)
        s.left_margin, s.right_margin = Inches(left), Inches(right)


def _a4(doc):
    for s in doc.sections:
        s.page_width, s.page_height = Inches(8.27), Inches(11.69)


def add_page_numbers(doc):
    """'Page X of Y' at the bottom right of every page."""
    for s in doc.sections:
        p = s.footer.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = p.add_run("Page ")
        r.font.size = Pt(8)
        _field(p, "PAGE")
        r2 = p.add_run(" of ")
        r2.font.size = Pt(8)
        _field(p, "NUMPAGES")


def _field(p, code):
    run = p.add_run()
    run.font.size = Pt(8)
    for tag, text in (("begin", None), (None, code), ("separate", None), (None, "1"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
            run._r.append(el)
        elif text == code:
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = f" {code} "
            run._r.append(it)
        else:
            t = OxmlElement("w:t")
            t.text = text
            run._r.append(t)


def apply_layout(rendered_or_template: Path, out_path: Path, layout: str,
                 letterhead_path: Path | None = None, page_numbers=False,
                 preprinted_top=1.9, preprinted_bottom=1.2) -> Path:
    """Wrap a document in the chosen layout. Works on templates before rendering,
    so variables inside the letterhead header are filled in the same render pass."""
    if layout in ("letterhead", "firm") and letterhead_path and Path(letterhead_path).exists():
        base = Document(str(letterhead_path))
        body = base.element.body
        for child in list(body):
            if child.tag != qn("w:sectPr"):
                body.remove(child)
        comp = Composer(base)
        comp.append(Document(str(rendered_or_template)))
        doc = comp.doc
        # docxcompose may append a trailing empty paragraph; harmless.
    else:
        doc = Document(str(rendered_or_template))
        _strip_headers(doc)
        if layout == "preprinted":
            _set_margins(doc, top=preprinted_top, bottom=preprinted_bottom)
        else:
            _set_margins(doc)
    if page_numbers:
        add_page_numbers(doc)
    doc.save(str(out_path))
    return out_path


# ------------------------------------------------------------------ built-in letterheads
def _rule(paragraph, color="2F328A", size=12):
    pPr = paragraph._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", str(size)), ("space", "4"), ("color", color)):
        bottom.set(qn(f"w:{k}"), v)
    bdr.append(bottom)
    pPr.append(bdr)


def _top_rule(paragraph, color="5C9E30", size=8):
    pPr = paragraph._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    top = OxmlElement("w:top")
    for k, v in (("val", "single"), ("sz", str(size)), ("space", "4"), ("color", color)):
        top.set(qn(f"w:{k}"), v)
    bdr.append(top)
    pPr.append(bdr)


def build_firm_letterhead(out_path: Path, logo: Path | None = None) -> Path:
    """RRBP Advisors letterhead: logo + name + offices in header; addresses and www.rrbp.in in footer."""
    logo = logo or paths.logo_path()
    doc = Document()
    _a4(doc)
    s = doc.sections[0]
    s.top_margin, s.bottom_margin = Inches(1.45), Inches(1.0)
    s.left_margin = s.right_margin = Inches(0.9)
    s.header_distance, s.footer_distance = Inches(0.35), Inches(0.3)

    hdr = s.header
    tbl = hdr.add_table(rows=1, cols=2, width=Inches(6.47))
    tbl.autofit = False
    left, right = tbl.rows[0].cells
    left.width, right.width = Inches(1.3), Inches(5.17)
    lp = left.paragraphs[0]
    if logo and Path(logo).exists():
        try:
            lp.add_run().add_picture(str(logo), height=Inches(0.75))
        except Exception:
            logo = None
    if not logo:
        r = lp.add_run("RRBP")
        r.bold, r.font.size, r.font.color.rgb = True, Pt(26), NAVY
    rp = right.paragraphs[0]
    rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = rp.add_run(FIRM_NAME)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(18), NAVY
    rp2 = right.add_paragraph()
    rp2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = rp2.add_run("Tax | Legal | Regulatory | GIFT IFSC Advisory")
    r.font.size, r.font.color.rgb = Pt(9), GREEN
    rp3 = right.add_paragraph()
    rp3.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = rp3.add_run(FIRM_OFFICES)
    r.font.size = Pt(8.5)
    sep = hdr.add_paragraph()
    _rule(sep)
    hdr.paragraphs[0].text = ""

    ftr = s.footer
    fp = ftr.paragraphs[0]
    _top_rule(fp)
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp.add_run("GIFT City: 16th Floor, Unit No. 1621, Block No 13B, Zone-1, Signature Building, "
                   "GIFT SEZ, GIFT City, Gandhinagar 382050")
    r.font.size = Pt(7.5)
    fp2 = ftr.add_paragraph()
    fp2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp2.add_run("Corporate Office: 34, 4th Floor, Shree Krishna Centre, Mithakhali Circle, Navrangpura, "
                    "Ahmedabad 380009")
    r.font.size = Pt(7.5)
    fp3 = ftr.add_paragraph()
    fp3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp3.add_run(f"{FIRM_WEBSITE}  |  {FIRM_EMAIL}  |  079 4800 4962")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(8), NAVY
    doc.save(str(out_path))
    return out_path


def build_generic_client_letterhead(out_path: Path) -> Path:
    """Variable-driven shell: works for any entity in the master."""
    doc = Document()
    _a4(doc)
    s = doc.sections[0]
    s.top_margin, s.bottom_margin = Inches(1.5), Inches(1.0)
    s.left_margin = s.right_margin = Inches(1.0)
    s.header_distance = Inches(0.4)
    hdr = s.header
    p = hdr.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("{{ entity.name | upper }}")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(15), NAVY
    p2 = hdr.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p2.add_run("{%if entity.cin %}CIN: {{ entity.cin }}{%endif%}{%if entity.llpin %}LLPIN: "
                   "{{ entity.llpin }}{%endif%}")
    r.font.size = Pt(9)
    p3 = hdr.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p3.add_run("Regd. Office: {{ entity.registered_office }}")
    r.font.size = Pt(9)
    _rule(p3)
    ftr = s.footer
    fp = ftr.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _top_rule(fp, color="999999", size=4)
    r = fp.add_run("{%if entity.email %}Email: {{ entity.email }}{%endif%}"
                   "{%if entity.phone %}  |  Tel: {{ entity.phone }}{%endif%}"
                   "{%if entity.website %}  |  {{ entity.website }}{%endif%}")
    r.font.size = Pt(8)
    doc.save(str(out_path))
    return out_path


def copy_header_from(src: Path):  # pragma: no cover - kept for future use
    return copy.deepcopy(Document(str(src)).sections[0].header._element)

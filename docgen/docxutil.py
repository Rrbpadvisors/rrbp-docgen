"""Low-level helpers for reading and rewriting text inside .docx files.

Word splits a sentence into many "runs" (formatting chunks), so a value such as
a CIN may be spread over several runs. replace_in_paragraph() handles that by
merging only the runs that the match touches, keeping the formatting of the
first run, and leaving the rest of the paragraph untouched.
"""
from __future__ import annotations

import re
import subprocess
import threading
from pathlib import Path

from docx import Document
from docx.text.paragraph import Paragraph

from . import paths


def resolve(path_str: str | Path) -> Path:
    """Find a stored file even if the data folder moved (e.g. after a restore)."""
    p = Path(path_str)
    if p.exists():
        return p
    for sub in ("templates", "letterheads"):
        alt = paths.data_dir() / sub / p.name
        if alt.exists():
            return alt
    return p


def iter_paragraphs(doc):
    """All paragraphs: body, tables (nested), headers and footers."""
    def walk(container):
        for p in container.paragraphs:
            yield p
        for t in getattr(container, "tables", []):
            for row in t.rows:
                for cell in row.cells:
                    yield from walk(cell)

    yield from walk(doc)
    for s in doc.sections:
        for part in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            try:
                if part is not None and not part.is_linked_to_previous:
                    yield from walk(part)
            except Exception:
                pass


def body_paragraphs(doc):
    def walk(container):
        for p in container.paragraphs:
            yield p
        for t in getattr(container, "tables", []):
            for row in t.rows:
                for cell in row.cells:
                    yield from walk(cell)
    yield from walk(doc)


def doc_text(doc, include_headers=False) -> str:
    it = iter_paragraphs(doc) if include_headers else body_paragraphs(doc)
    seen, lines = set(), []
    for p in it:
        if id(p._p) in seen:
            continue
        seen.add(id(p._p))
        lines.append(p.text)
    return "\n".join(lines)


def replace_in_paragraph(p: Paragraph, find: str, repl: str, case_insensitive=False) -> int:
    """Replace every occurrence of `find` in paragraph `p`, across runs. Returns count."""
    count = 0
    flags = re.I if case_insensitive else 0
    pattern = re.compile(re.escape(find), flags)
    guard = 0
    while guard < 200:
        guard += 1
        runs = p.runs
        if not runs:
            return count
        texts = [r.text for r in runs]
        full = "".join(texts)
        m = pattern.search(full)
        if not m:
            return count
        start, end = m.span()
        # locate runs touched by the match
        pos, first, last = 0, None, None
        offsets = []
        for i, t in enumerate(texts):
            offsets.append(pos)
            if first is None and start < pos + len(t):
                first = i
            if end <= pos + len(t):
                last = i
                break
            pos += len(t)
        if first is None or last is None:
            return count
        f_off = start - offsets[first]
        l_off = end - offsets[last]
        if first == last:
            t = texts[first]
            runs[first].text = t[:f_off] + repl + t[l_off:]
        else:
            runs[first].text = texts[first][:f_off] + repl
            for i in range(first + 1, last):
                runs[i].text = ""
            runs[last].text = texts[last][l_off:]
        count += 1
        # avoid re-matching inside the replacement when repl contains find
        if find.lower() in repl.lower():
            return count
    return count


def replace_everywhere(doc, find: str, repl: str, case_insensitive=False) -> int:
    seen, total = set(), 0
    for p in iter_paragraphs(doc):
        if id(p._p) in seen:
            continue
        seen.add(id(p._p))
        if (find.lower() in p.text.lower()) if case_insensitive else (find in p.text):
            total += replace_in_paragraph(p, find, repl, case_insensitive)
    return total


def soffice_path() -> str | None:
    import shutil
    for cand in ("soffice", "libreoffice",
                 r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        found = shutil.which(cand) or (cand if Path(cand).exists() else None)
        if found:
            return found
    return None


_SOFFICE_LOCK = threading.Lock()


def convert_with_soffice(src: Path, fmt: str, outdir: Path) -> Path:
    exe = soffice_path()
    if not exe:
        raise RuntimeError("LibreOffice not found")
    profile = (paths.data_dir() / "lo_profile").resolve().as_uri()
    # LibreOffice cannot run two conversions on one profile at the same time
    with _SOFFICE_LOCK:
        subprocess.run([exe, f"-env:UserInstallation={profile}", "--headless", "--norestore",
                        "--convert-to", fmt, "--outdir", str(outdir), str(src)],
                       check=True, capture_output=True, timeout=180)
    out = outdir / (src.stem + "." + fmt.split(":")[0])
    if not out.exists():
        raise RuntimeError(f"Conversion to {fmt} failed")
    return out


def open_any(path: Path):
    """Open .docx directly; convert .doc / .rtf / .odt via Word or LibreOffice first."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".docx":
        return Document(str(path)), path
    if ext in (".doc", ".rtf", ".odt"):
        out_dir = paths.sub("tmp")
        out = out_dir / (path.stem + ".docx")
        try:
            from .exporter import word_convert
            word_convert(path, out, fmt="docx")
        except Exception:
            out = convert_with_soffice(path, "docx", out_dir)
        return Document(str(out)), out
    if ext == ".pdf":
        return pdf_to_docx(path)
    raise ValueError(f"Unsupported file type: {ext}")


def pdf_to_docx(path: Path):
    """Text-based PDF -> simple .docx (one paragraph per text line block)."""
    text = ""
    try:
        import pdfplumber
        with pdfplumber.open(str(path)) as pdf:
            text = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
    except Exception:
        try:
            from pypdf import PdfReader
            text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
        except Exception:
            text = ""
    if len(text.strip()) < 20:
        raise ValueError("This PDF has no readable text (it is probably a scan). "
                         "Please upload the Word version, or OCR the PDF first.")
    doc = Document()
    para = []
    for line in text.splitlines():
        if line.strip():
            para.append(line.strip())
        elif para:
            doc.add_paragraph(" ".join(para))
            para = []
    if para:
        doc.add_paragraph(" ".join(para))
    out = paths.sub("tmp") / (path.stem + "_from_pdf.docx")
    doc.save(str(out))
    return doc, out

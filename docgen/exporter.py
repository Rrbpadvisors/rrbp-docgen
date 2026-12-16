"""DOCX -> PDF conversion, PDF/A, DRAFT watermark, combined PDFs with bookmarks.

On Windows the app drives Microsoft Word itself (exact print fidelity).
If Word is not installed it falls back to LibreOffice (free) running in the background.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import threading
from pathlib import Path

from .docxutil import convert_with_soffice, soffice_path

WD_FORMAT_PDF = 17
WD_FORMAT_DOCX = 16


def word_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import win32com.client  # noqa: F401
        return True
    except Exception:
        return False


_WORD_LOCK = threading.Lock()


def word_convert(src: Path, dest: Path, fmt="pdf", pdfa=False):
    """Convert with Microsoft Word (Windows only). One conversion at a time."""
    with _WORD_LOCK:
        _word_convert(src, dest, fmt, pdfa)


def _word_convert(src: Path, dest: Path, fmt="pdf", pdfa=False):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        doc = word.Documents.Open(str(Path(src).resolve()), ReadOnly=True, AddToRecentFiles=False)
        try:
            if fmt == "pdf":
                doc.ExportAsFixedFormat(OutputFileName=str(Path(dest).resolve()), ExportFormat=WD_FORMAT_PDF,
                                        OpenAfterExport=False, OptimizeFor=0, CreateBookmarks=1,
                                        DocStructureTags=True, UseISO19005_1=bool(pdfa))
            else:
                doc.SaveAs2(str(Path(dest).resolve()), FileFormat=WD_FORMAT_DOCX)
        finally:
            doc.Close(SaveChanges=False)
    finally:
        word.Quit()
        pythoncom.CoUninitialize()


def to_pdf(docx: Path, pdf: Path, pdfa=False, engine="auto") -> Path:
    docx, pdf = Path(docx), Path(pdf)
    if engine == "none":
        raise RuntimeError("PDF files are made by the server version. This test copy makes the Word file only.")
    errors = []
    if engine in ("auto", "word") and word_available():
        try:
            word_convert(docx, pdf, "pdf", pdfa)
            return pdf
        except Exception as e:  # fall through to LibreOffice
            errors.append(f"Word: {e}")
    if soffice_path():
        import uuid
        tmp = pdf.parent / f".convert_{uuid.uuid4().hex[:8]}"
        tmp.mkdir(exist_ok=True)
        fmt = ('pdf:writer_pdf_Export:{"SelectPdfVersion":{"type":"long","value":"1"}}' if pdfa else "pdf")
        try:
            out = convert_with_soffice(docx, fmt, tmp)
            shutil.move(str(out), str(pdf))
            shutil.rmtree(tmp, ignore_errors=True)
            return pdf
        except Exception as e:
            errors.append(f"LibreOffice: {e}")
            shutil.rmtree(tmp, ignore_errors=True)
    raise RuntimeError("PDF conversion needs Microsoft Word or LibreOffice installed. " + " | ".join(errors))


def watermark_pdf(pdf: Path, text="DRAFT"):
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import Color
    from reportlab.pdfgen import canvas
    reader = PdfReader(str(pdf))
    writer = PdfWriter()
    for page in reader.pages:
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=(w, h))
        c.setFillColor(Color(0.75, 0.1, 0.1, alpha=0.15))
        c.setFont("Helvetica-Bold", 110)
        c.translate(w / 2, h / 2)
        c.rotate(45)
        c.drawCentredString(0, -35, text)
        c.save()
        buf.seek(0)
        page.merge_page(PdfReader(buf).pages[0])
        writer.add_page(page)
    with open(pdf, "wb") as f:
        writer.write(f)


def combine_pdfs(items: list[tuple[str, Path]], out: Path) -> Path:
    """items = [(bookmark title, pdf path)] -> one PDF with a bookmark per document."""
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    for title, path in items:
        start = len(writer.pages)
        for page in PdfReader(str(path)).pages:
            writer.add_page(page)
        writer.add_outline_item(title, start)
    with open(out, "wb") as f:
        writer.write(f)
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_unused_for_final(docx: Path):
    """Placeholder for future cleanup (e.g. removing content controls)."""
    return docx

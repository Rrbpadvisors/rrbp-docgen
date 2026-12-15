"""Engine self-test: formatting, detection, sample->template, rendering in every layout.
Run:  python tests\\test_engine.py      (prints OK when all checks pass)"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["RRBP_DOCGEN_HOME"] = tempfile.mkdtemp(prefix="docgen_test_")

from docx import Document  # noqa: E402

from docgen import db as D, detector, formatters as F, generator, samples, templater  # noqa: E402
from docgen.docxutil import doc_text  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main():
    # formatting
    check(F.inr(12345678) == "1,23,45,678", "inr grouping")
    check(F.inr_words(1000000) == "Rupees Ten Lakh only", "inr words")
    check(F.inr_words(25000000) == "Rupees Two Crore Fifty Lakh only", "crore words")
    check(F.long_date("2026-10-12") == "12th October, 2026", "long date")
    check(F.long_date("21/03/2026") == "21st March, 2026", "ordinal st")
    check(F.fy("2026-03-31") == "2025-26" and F.fy("2026-04-01") == "2026-27", "financial year")
    check(F.words_to_number("Rupees Fifty Lakh only") == 5000000, "words to number")

    db = D.Database()
    samples.seed(db)
    check(len(db.templates(status="Approved")) == 10, "starter templates")

    # detection on the raw sample
    raw = next((Path(os.environ["RRBP_DOCGEN_HOME"]) / "samples").glob("*.docx"))
    res = detector.detect(doc_text(Document(str(raw))))
    keys = {c.key for c in res.candidates if c.accepted}
    for k in ("entity.cin", "entity.name", "entity.registered_office", "meeting.date", "person1.din",
              "person1.name", "custom.amount_1"):
        check(k in keys, f"detect {k}")

    # sample -> template -> render
    tpl = Path(os.environ["RRBP_DOCGEN_HOME"]) / "t.docx"
    counts = templater.make_template(raw, res.candidates, tpl)
    check(counts.get("entity.cin") == 1, "template replacement")
    ctx = {"entity": {"name": "Test Co Private Limited", "cin": "U12345GJ2020PTC123456",
                      "registered_office": "Ahmedabad - 380009"},
           "meeting": {"date": "2026-11-05", "number": "5th", "time": "3:00 P.M."},
           "person1": {"name": "A B", "din": "11111111", "pan": "ABCPA1234B"},
           "person2": {"name": "C D", "din": "22222222"},
           "signatory": {"email": "a@b.in", "mobile": "9999999999"},
           "custom": {"amount_1": "7500000"}}
    out = Path(os.environ["RRBP_DOCGEN_HOME"]) / "r.docx"
    templater.render(tpl, ctx, out)
    text = doc_text(Document(str(out)))
    check("Rupees Seventy Five Lakh only" in text and "75,00,000" in text, "rendered amount")
    check("5TH NOVEMBER, 2026" in text, "rendered upper date")
    check("TEST CO PRIVATE LIMITED" in text, "rendered upper name")

    # generate every starter template in every layout (DOCX only - PDF needs Word/LibreOffice)
    e = db.entities()[0]
    m = db.meetings(e["id"])[0]
    ctx = templater.build_context(db, e["id"], m["id"])
    outdir = Path(os.environ["RRBP_DOCGEN_HOME"]) / "out"
    for t in db.templates():
        for lay in ("letterhead", "firm", "preprinted", "plain"):
            r = generator.generate(db, t["id"], ctx, generator.GenOptions(layout=lay, make_pdf=False,
                                                                         out_dir=outdir), e["id"])
            check(r.docx and r.docx.exists(), f"generate {t['title']} / {lay}")
            body = doc_text(Document(str(r.docx)), include_headers=True)
            check("{{" not in body and "{%" not in body, f"unrendered tags in {t['title']} / {lay}")
    print("OK - all engine checks passed")


if __name__ == "__main__":
    main()

"""Template Studio: turn a filled-in sample document into a reusable template.

1. Open a sample (.docx, .doc, or text PDF) - or drop it on this screen.
2. The app proposes variables (blue = identifier, green = context, purple = linked, amber = AI).
3. Tick / untick, rename, choose a format, or select any text and add it yourself.
4. Save as template. It goes to the Library as Draft until approved.
"""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QTextBrowser, QComboBox,
                               QTableWidgetItem, QFileDialog, QCheckBox, QHeaderView)

from .. import ai_assist, detector, paths, templater
from ..detector import Candidate, VARIABLES
from ..docxutil import doc_text, open_any
from .library import TemplateMetaDialog
from .widgets import page, header, card, label, button, table, info, warn, ask, Worker, open_path

COLORS = {"pattern": "#D6E4FF", "context": "#DDF0D0", "link": "#EADCF7", "ai": "#FFE8B3", "manual": "#FFD6D6"}
FILTERS = ["", "upper", "title_case", "long_date", "long_date | upper", "short_date", "us_date", "inr",
           "rupees", "inr_words", "fy"]


class StudioPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        self.sample_docx: Path | None = None
        self.text = ""
        self.cands: list[Candidate] = []
        self.setAcceptDrops(True)

        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("Template Studio",
                             "Open a filled-in sample (Word or text PDF). The app finds the details that change "
                             "between clients; you confirm them, and it saves a reusable template."))
        bar = QHBoxLayout()
        bar.addWidget(button("Open sample…", self.open_sample, "primary"))
        bar.addWidget(button("Try the included sample", self.try_sample))
        self.file_lbl = label("No sample loaded — you can also drop a file here.", "muted")
        bar.addWidget(self.file_lbl, 1)
        self.ai_btn = button("AI assist (Pass 4)", self.run_ai, tip="Ask Claude to propose what the rules missed. "
                             "Identifiers are masked before sending. Enable in Settings.")
        bar.addWidget(self.ai_btn)
        lay.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        left, ll = card()
        lh = QHBoxLayout()
        lh.addWidget(label("Sample document", "h2"))
        lh.addStretch()
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Highlighted sample", "Template preview"])
        self.view_mode.currentIndexChanged.connect(self.redraw)
        lh.addWidget(self.view_mode)
        ll.addLayout(lh)
        legend = "  ".join(f"<span style='background:{c};padding:1px 6px'>{n}</span>" for n, c in
                           (("identifier", COLORS["pattern"]), ("context", COLORS["context"]),
                            ("linked", COLORS["link"]), ("AI", COLORS["ai"]), ("added by you", COLORS["manual"])))
        ll.addWidget(label(legend, "muted"))
        self.viewer = QTextBrowser()
        self.viewer.setOpenLinks(False)
        ll.addWidget(self.viewer, 1)
        ll.addWidget(button("Make selected text a variable", self.add_selection,
                            tip="Select words in the sample above, then click"))
        split.addWidget(left)

        right, rl = card()
        rl.addWidget(label("Proposed variables", "h2"))
        rl.addWidget(label("Untick anything that is boilerplate. Change the variable to link it to the entity "
                           "master (entity.*, meeting.*, signatory.*) — those fill automatically later.",
                           "muted", True))
        self.tbl = table(["Use", "Found text", "Variable", "Format", "Times", "Found by", "Why"], 1,
                         select_rows=False)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.tbl.setColumnWidth(1, 220)
        self.tbl.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        rl.addWidget(self.tbl, 1)
        rb = QHBoxLayout()
        self.approve_now = QCheckBox("Approve immediately")
        rb.addWidget(self.approve_now)
        rb.addStretch()
        rb.addWidget(button("Untick all", lambda: self.set_all(False)))
        rb.addWidget(button("Tick all", lambda: self.set_all(True)))
        rb.addWidget(button("Save as template", self.save, "primary"))
        rl.addLayout(rb)
        split.addWidget(right)
        split.setSizes([560, 720])
        lay.addWidget(split, 1)

    # ------------------------------------------------------------- loading
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.load_file(Path(urls[0].toLocalFile()))

    def open_sample(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Open a sample document", "",
                                            "Documents (*.docx *.doc *.rtf *.odt *.pdf)")
        if fn:
            self.load_file(Path(fn))

    def try_sample(self):
        files = list(paths.sub("samples").glob("*.docx"))
        if files:
            self.load_file(files[0])

    def load(self, file=None, **_):
        if file:
            self.load_file(Path(file))

    def load_file(self, path: Path):
        try:
            doc, docx_path = open_any(path)
        except Exception as e:
            warn(self, f"Could not open {path.name}:\n\n{e}")
            return
        self.sample_docx = docx_path
        self.sample_name = path.stem
        self.text = doc_text(doc, include_headers=False)
        res = detector.detect(self.text)
        self.cands = res.candidates
        self.file_lbl.setText(f"{path.name} — {len(self.cands)} variables proposed")
        self.view_mode.setCurrentIndex(0)
        self.fill()
        self.redraw()
        if path.suffix.lower() == ".pdf":
            info(self, "This PDF was converted to a simple Word layout. Check formatting in Word after saving, "
                       "or upload the original Word file for best results.")

    # ------------------------------------------------------------- table
    def fill(self):
        self.tbl.blockSignals(True)
        self.tbl.setRowCount(0)
        keys = sorted(set(VARIABLES) | {c.key for c in self.cands})
        for r, c in enumerate(self.cands):
            self.tbl.insertRow(r)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked if c.accepted else Qt.Unchecked)
            self.tbl.setItem(r, 0, chk)
            t = QTableWidgetItem(c.text)
            t.setToolTip(c.text)
            t.setBackground(Qt.GlobalColor.transparent)
            self.tbl.setItem(r, 1, t)
            kc = QComboBox()
            kc.setEditable(True)
            kc.addItems(keys)
            kc.setCurrentText(c.key)
            kc.currentTextChanged.connect(lambda v, c=c: self._set(c, "key", v.strip()))
            self.tbl.setCellWidget(r, 2, kc)
            fc = QComboBox()
            fc.setEditable(True)
            fc.addItems(FILTERS)
            fc.setCurrentText(c.filter)
            fc.currentTextChanged.connect(lambda v, c=c: self._set(c, "filter", v.strip()))
            self.tbl.setCellWidget(r, 3, fc)
            self.tbl.setItem(r, 4, QTableWidgetItem(str(c.count)))
            src = QTableWidgetItem({"pattern": "identifier", "context": "context", "link": "linked",
                                    "ai": "AI", "manual": "you"}.get(c.source, c.source))
            from PySide6.QtGui import QColor
            src.setBackground(QColor(COLORS.get(c.source, "#FFFFFF")))
            self.tbl.setItem(r, 5, src)
            self.tbl.setItem(r, 6, QTableWidgetItem(c.reason))
        self.tbl.blockSignals(False)
        if not getattr(self, "_connected", False):
            self.tbl.itemChanged.connect(self._item_changed)
            self._connected = True

    def _item_changed(self, it):
        if it.column() == 0 and it.row() < len(self.cands):
            self.cands[it.row()].accepted = it.checkState() == Qt.Checked
            self.redraw()

    def _set(self, c, attr, val):
        setattr(c, attr, val)
        self.redraw()

    def set_all(self, state):
        for i, c in enumerate(self.cands):
            c.accepted = state
            self.tbl.item(i, 0).setCheckState(Qt.Checked if state else Qt.Unchecked)
        self.redraw()

    # ------------------------------------------------------------- view
    def _spans(self):
        """Non-overlapping (start, end, candidate) for accepted candidates, longest first."""
        taken, spans = [], []
        for c in sorted([c for c in self.cands if c.accepted and c.text], key=lambda c: -len(c.text)):
            start = 0
            while True:
                i = self.text.find(c.text, start)
                if i < 0:
                    break
                j = i + len(c.text)
                if not any(a < j and i < b for a, b in taken):
                    taken.append((i, j))
                    spans.append((i, j, c))
                start = j
        return sorted(spans, key=lambda s: s[0])

    def redraw(self):
        if not self.text:
            self.viewer.setHtml("<p style='color:#6B7080'>Open a sample to begin.</p>")
            return
        preview = self.view_mode.currentIndex() == 1
        out, pos = [], 0
        for i, j, c in self._spans():
            out.append(html.escape(self.text[pos:i]))
            shown = c.expression if preview else self.text[i:j]
            out.append(f"<span style='background:{COLORS.get(c.source, '#eee')}' title='{html.escape(c.key)}'>"
                       f"{html.escape(shown)}</span>")
            pos = j
        out.append(html.escape(self.text[pos:]))
        body = "".join(out).replace("\n", "<br>")
        self.viewer.setHtml(f"<div style='font-family:Cambria,serif;font-size:11pt;line-height:150%'>{body}</div>")

    def add_selection(self):
        sel = self.viewer.textCursor().selectedText().replace(" ", "\n").strip()
        if self.view_mode.currentIndex() == 1:
            warn(self, "Switch to 'Highlighted sample' view to select text from the original document.")
            return
        if not sel or sel not in self.text:
            warn(self, "Select some text in the sample first (within one paragraph).")
            return
        for c in self.cands:
            if c.text == sel:
                c.accepted = True
                self.fill()
                self.redraw()
                return
        c = Candidate(sel, detector.suggest_key(sel), "Added by you", "manual", 1.0,
                      count=self.text.count(sel), reason="Selected manually")
        self.cands.append(c)
        self.fill()
        self.redraw()
        self.tbl.scrollToBottom()

    # ------------------------------------------------------------- AI
    def run_ai(self):
        if not self.text:
            warn(self, "Open a sample first.")
            return
        if self.db.get_setting("ai_enabled", "0") != "1":
            warn(self, "AI assist is off. Turn it on and add an Anthropic API key in Settings.\n\n"
                       "Identifiers already found (CIN, PAN, DIN, names, addresses) are masked before sending.")
            return
        self.ai_btn.setEnabled(False)
        self.ai_btn.setText("Asking Claude…")
        self.worker = Worker(ai_assist.suggest, self.text, self.cands, self.db.get_setting("ai_key", ""),
                             self.db.get_setting("ai_model", ai_assist.DEFAULT_MODEL), self.db)
        self.worker.done.connect(self._ai_done)
        self.worker.failed.connect(self._ai_failed)
        self.worker.start()

    def _ai_done(self, items):
        self.ai_btn.setEnabled(True)
        self.ai_btn.setText("AI assist (Pass 4)")
        existing = {c.text for c in self.cands}
        new = [c for c in items if c.text not in existing]
        for c in new:
            c.count = self.text.count(c.text)
        self.cands.extend(new)
        self.fill()
        self.redraw()
        info(self, f"AI proposed {len(new)} more variable(s). They are unticked — review and tick the ones you want.")

    def _ai_failed(self, msg):
        self.ai_btn.setEnabled(True)
        self.ai_btn.setText("AI assist (Pass 4)")
        warn(self, f"AI assist failed:\n\n{msg}")

    # ------------------------------------------------------------- save
    def save(self):
        if not self.sample_docx:
            warn(self, "Open a sample first.")
            return
        acc = [c for c in self.cands if c.accepted]
        if not acc and not ask(self, "No variables are ticked. Save the sample as a fixed template anyway?"):
            return
        bad = [c.key for c in acc if not c.key or " " in c.key]
        if bad:
            warn(self, "Variable names cannot be blank or contain spaces. Use dots and underscores, "
                       "e.g. custom.bank_name.")
            return
        guess_cat = "Board Meetings" if "board" in self.text.lower() else "General Correspondence"
        dlg = TemplateMetaDialog(self, self.db, {"title": getattr(self, "sample_name", "New template"),
                                                 "category": guess_cat,
                                                 "status": "Approved" if self.approve_now.isChecked() else "Draft"},
                                 "Save as template")
        if not dlg.exec():
            return
        out = paths.sub("tmp") / "new_template.docx"
        counts = templater.make_template(self.sample_docx, acc, out)
        probs = templater.check_template(out)
        if probs:
            warn(self, "The template was created but has problems:\n\n" + "\n".join(probs))
        meta = dlg.values()
        tid = self.db.add_template(meta, out, f"Created from sample with {len(acc)} variables",
                                   templater.plain_text(out))
        if meta["status"] == "Approved":
            self.db.set_template_status(tid, "Approved")
        missing = [c.key for c in acc if counts.get(c.key, 0) == 0]
        msg = f"Template saved with {sum(counts.values())} replacements."
        if missing:
            msg += ("\n\nThese could not be placed (text split by special formatting): "
                    + ", ".join(sorted(set(missing))) + ". Add them in Word as {{ variable }}.")
        if ask(self, msg + "\n\nOpen it in the Library now?"):
            self.win.go("library", select=tid)

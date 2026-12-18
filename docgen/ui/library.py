"""Template Library: browse, search, version, approve and maintain templates."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QComboBox, QTreeWidget,
                               QTreeWidgetItem, QSplitter, QDialog, QFormLayout, QDialogButtonBox,
                               QFileDialog, QInputDialog, QPlainTextEdit, QTextBrowser)

from .. import db as D, paths, templater
from ..docxutil import resolve
from .widgets import (page, header, card, label, button, table, fill_table, selected_id, info, warn, ask,
                      open_path)


class TemplateMetaDialog(QDialog):
    def __init__(self, parent, db, meta=None, title="Template details"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        meta = meta or {}
        f = QFormLayout(self)
        self.title = QLineEdit(meta.get("title", ""))
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.addItems(db.categories())
        self.category.setCurrentText(meta.get("category") or "Board Meetings")
        self.doc_type = QComboBox()
        self.doc_type.setEditable(True)
        self.doc_type.addItems(db.doc_types())
        self.doc_type.setCurrentText(meta.get("doc_type") or "Resolution")
        self.tags = QLineEdit(meta.get("tags") or "")
        self.tags.setPlaceholderText("words that help search, e.g. borrowing 180 bank")
        self.law_ref = QLineEdit(meta.get("law_ref") or "")
        self.law_ref.setPlaceholderText("e.g. Companies Act 2013 s.179(3)")
        self.applies = QComboBox()
        self.applies.setEditable(True)
        self.applies.addItems(["All companies", "Private Limited", "Public Limited", "LLP", "IFSC units", "All"])
        self.applies.setCurrentText(meta.get("applies_to") or "All companies")
        self.pattern = QLineEdit(meta.get("filename_pattern") or "")
        self.pattern.setPlaceholderText("{{ doc.date | iso }}_{{ entity.short_name or entity.name }}_Title")
        self.status = QComboBox()
        self.status.addItems(["Draft", "Approved", "Retired"])
        self.status.setCurrentText(meta.get("status") or "Draft")
        f.addRow("Title *", self.title)
        f.addRow("Category", self.category)
        f.addRow("Document type", self.doc_type)
        f.addRow("Tags", self.tags)
        f.addRow("Law reference", self.law_ref)
        f.addRow("Applies to", self.applies)
        f.addRow("File name pattern", self.pattern)
        f.addRow("Status", self.status)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _ok(self):
        if not self.title.text().strip():
            warn(self, "Please give the template a title.")
            return
        self.accept()

    def values(self):
        return dict(title=self.title.text().strip(), category=self.category.currentText().strip(),
                    doc_type=self.doc_type.currentText().strip(), tags=self.tags.text().strip(),
                    law_ref=self.law_ref.text().strip(), applies_to=self.applies.currentText().strip(),
                    filename_pattern=self.pattern.text().strip(), status=self.status.currentText())


class LibraryPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("Template Library",
                             "Every approved template appears in Generate. Templates are ordinary Word files — "
                             "open one in Word to edit wording, then upload it as a new version."))

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, tags, law reference or text… (e.g. borrowing 180)")
        self.search.textChanged.connect(self.refresh)
        self.status = QComboBox()
        self.status.addItems(["All statuses", "Approved", "Draft", "Retired"])
        self.status.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.status)
        bar.addWidget(button("+ New from sample", lambda: win.go("studio"), "primary",
                             "Upload a filled-in sample; the app finds the variables"))
        bar.addWidget(button("Import ready template", self.import_ready,
                             tip="Upload a .docx that already contains {{ variables }}"))
        lay.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMaximumWidth(240)
        self.tree.itemSelectionChanged.connect(self.refresh)
        split.addWidget(self.tree)

        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        self.tbl = table(["Title", "Category", "Type", "Status", "Ver.", "Law reference", "Review"], 0)
        self.tbl.itemSelectionChanged.connect(self.show_detail)
        self.tbl.doubleClicked.connect(self.use)
        mv.addWidget(self.tbl)
        split.addWidget(mid)

        det, dl = card()
        self.d_title = label("Select a template", "h2", True)
        dl.addWidget(self.d_title)
        self.d_meta = label("", "muted", True)
        dl.addWidget(self.d_meta)
        dl.addWidget(label("Variables used", "h2"))
        self.d_vars = QTextBrowser()
        self.d_vars.setMaximumHeight(170)
        dl.addWidget(self.d_vars)
        dl.addWidget(label("Versions", "h2"))
        self.d_versions = table(["Ver.", "Saved", "Approved by", "Notes"], 3)
        self.d_versions.setMaximumHeight(130)
        self.d_versions.doubleClicked.connect(self.open_version)
        dl.addWidget(self.d_versions)
        r1 = QHBoxLayout()
        r1.addWidget(button("Use ▶", self.use, "primary"))
        r1.addWidget(button("Open in Word", self.open_word))
        r1.addWidget(button("New version…", self.new_version, tip="Upload an edited copy as the next version"))
        dl.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(button("Approve", lambda: self.set_status("Approved"), "success"))
        r2.addWidget(button("Mark draft", lambda: self.set_status("Draft")))
        r2.addWidget(button("Retire", lambda: self.set_status("Retired")))
        dl.addLayout(r2)
        r3 = QHBoxLayout()
        r3.addWidget(button("Edit", self.edit_meta, tip="Edit title, category, law reference"))
        r3.addWidget(button("Clear flag", self.clear_flag, tip="Mark as reviewed"))
        r3.addWidget(button("Duplicate", self.duplicate))
        r3.addWidget(button("Delete", self.delete, "danger"))
        dl.addLayout(r3)
        dl.addWidget(button("Flag templates after a law change…", self.flag_law,
                            tip="Marks every template citing a section for review"))
        dl.addStretch()
        det.setMinimumWidth(400)
        split.addWidget(det)
        split.setSizes([200, 620, 380])
        lay.addWidget(split, 1)
        self._select = None

    # ------------------------------------------------------------------
    def load(self, select=None, **_):
        self._select = select
        self.refresh()

    def refresh(self):
        cur_cat = None
        if self.tree.currentItem() and self.tree.currentItem().data(0, Qt.UserRole):
            cur_cat = self.tree.currentItem().data(0, Qt.UserRole)
        self.tree.blockSignals(True)
        self.tree.clear()
        all_it = QTreeWidgetItem(["All templates"])
        all_it.setData(0, Qt.UserRole, "")
        self.tree.addTopLevelItem(all_it)
        counts = {r["category"]: r["n"] for r in
                  self.db.q("SELECT category, COUNT(*) n FROM templates GROUP BY category")}
        for c in self.db.categories():
            it = QTreeWidgetItem([f"{c}  ({counts.get(c, 0)})"])
            it.setData(0, Qt.UserRole, c)
            self.tree.addTopLevelItem(it)
            if c == cur_cat:
                self.tree.setCurrentItem(it)
        if not self.tree.currentItem():
            self.tree.setCurrentItem(all_it)
        self.tree.blockSignals(False)
        st = self.status.currentText()
        rows = self.db.templates(self.search.text().strip(), cur_cat or "",
                                 "" if st.startswith("All") else st)
        fill_table(self.tbl, [[r["title"], r["category"], r["doc_type"], r["status"], r["current_version"],
                               r["law_ref"] or "", "⚑" if r["law_review"] else ""] for r in rows],
                   [r["id"] for r in rows])
        if self._select:
            for i in range(self.tbl.rowCount()):
                if self.tbl.item(i, 0).data(Qt.UserRole) == self._select:
                    self.tbl.selectRow(i)
            self._select = None

    def current(self):
        tid = selected_id(self.tbl)
        return self.db.template(tid) if tid else None

    def show_detail(self):
        t = self.current()
        if not t:
            return
        self.d_title.setText(t["title"])
        self.d_meta.setText(f"{t['category']} · {t['doc_type']} · {t['status']}\n"
                            f"Law: {t['law_ref'] or '—'} · Applies to: {t['applies_to'] or '—'}"
                            + ("\n⚑ Flagged for review" if t["law_review"] else ""))
        try:
            vs = templater.find_variables(resolve(t["file_path"]))
            html = "".join(f"<div><code>{v.key}</code>{(' | ' + ', '.join(v.filters)) if v.filters else ''}"
                           f" <span style='color:#6B7080'>— {v.label}</span></div>" for v in vs)
            probs = templater.check_template(resolve(t["file_path"]))
            if probs:
                html = "<div style='color:#B3261E'>" + "<br>".join(probs) + "</div>" + html
            self.d_vars.setHtml(html or "<i>No variables</i>")
        except Exception as e:
            self.d_vars.setPlainText(f"Could not read template: {e}")
        vers = self.db.template_versions(t["id"])
        fill_table(self.d_versions, [[v["version_no"], v["created_at"][:16], v["approved_by"] or "",
                                      v["notes"] or ""] for v in vers], [v["file_path"] for v in vers])

    def use(self):
        t = self.current()
        if t:
            if t["status"] != "Approved":
                warn(self, "Only approved templates can be used to generate documents. Approve it first.")
                return
            self.win.go("generate", template_id=t["id"])

    def open_word(self):
        t = self.current()
        if t:
            info(self, "The template opens in Word. After editing, save it under a new name and use "
                       "'Upload new version' — this keeps the version history intact.")
            # open a copy so the stored version is never edited in place
            tmp = paths.sub("tmp") / f"{t['title']} (v{t['current_version']}) - edit copy.docx"
            shutil.copy2(resolve(t["file_path"]), tmp)
            open_path(tmp)

    def open_version(self):
        p = selected_id(self.d_versions)
        if p:
            open_path(resolve(p))

    def new_version(self):
        t = self.current()
        if not t:
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Choose the edited template", "", "Word (*.docx)")
        if not fn:
            return
        probs = templater.check_template(Path(fn))
        if probs and not ask(self, "This file has template problems:\n\n" + "\n".join(probs) + "\n\nSave anyway?"):
            return
        notes, ok = QInputDialog.getText(self, "Version notes", "What changed in this version?")
        if not ok:
            return
        v = self.db.add_version(t["id"], Path(fn), notes, templater.plain_text(Path(fn)))
        self.db.set_template_status(t["id"], "Draft")
        info(self, f"Saved as version {v}. It is marked Draft until approved again.")
        self.refresh()

    def set_status(self, status):
        t = self.current()
        if t:
            self.db.set_template_status(t["id"], status)
            self.refresh()
            self.win.notify(f"{t['title']}: {status}")

    def edit_meta(self):
        t = self.current()
        if not t:
            return
        dlg = TemplateMetaDialog(self, self.db, t)
        if dlg.exec():
            vals = dlg.values()
            self.db.update_template_meta(t["id"], {**vals, "law_review": t["law_review"]})
            if vals["status"] != t["status"]:
                self.db.set_template_status(t["id"], vals["status"])
            self.refresh()

    def clear_flag(self):
        t = self.current()
        if t:
            self.db.exec("UPDATE templates SET law_review=0 WHERE id=?", (t["id"],))
            self.db.audit("template.review_cleared", str(t["id"]))
            self.refresh()

    def duplicate(self):
        t = self.current()
        if not t:
            return
        meta = {k: t[k] for k in ("title", "category", "doc_type", "tags", "law_ref", "applies_to",
                                  "filename_pattern")}
        meta.update(title=t["title"] + " (copy)", status="Draft")
        nid = self.db.add_template(meta, resolve(t["file_path"]), f"Copied from template {t['id']}",
                                   t.get("body_text") or "")
        self.load(select=nid)

    def delete(self):
        t = self.current()
        if t and ask(self, f"Delete '{t['title']}' and all its versions? Generated documents are not affected."):
            self.db.delete_template(t["id"])
            self.refresh()

    def import_ready(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Choose a template that already has {{ variables }}", "",
                                            "Word (*.docx)")
        if not fn:
            return
        probs = templater.check_template(Path(fn))
        if probs:
            warn(self, "Template problems found:\n\n" + "\n".join(probs))
            return
        dlg = TemplateMetaDialog(self, self.db, {"title": Path(fn).stem})
        if dlg.exec():
            tid = self.db.add_template(dlg.values(), Path(fn), "Imported", templater.plain_text(Path(fn)))
            self.load(select=tid)

    def flag_law(self):
        text, ok = QInputDialog.getText(self, "Law change",
                                        "Flag every template whose law reference contains:\n"
                                        "(e.g. s.180, SS-1, Companies Act 2013)")
        if ok and text.strip():
            n = self.db.flag_law_review(text.strip())
            info(self, f"{n} template(s) flagged for review.")
            self.refresh()

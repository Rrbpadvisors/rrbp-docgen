"""Generate: pick a template and a client, fill only the gaps, preview, and produce DOCX / PDF."""
from __future__ import annotations

import html
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QComboBox, QListWidget,
                               QListWidgetItem, QScrollArea, QFormLayout, QGroupBox, QPlainTextEdit,
                               QTextBrowser, QCheckBox, QRadioButton, QButtonGroup, QSplitter, QLabel)

from .. import generator, templater
from ..db import DIRECTOR_ROLES
from ..docxutil import resolve
from ..layout import LAYOUTS
from .widgets import (page, header, card, label, button, info, warn, Worker, open_path, open_folder, DateLine)

MASTER_ROOTS = ("entity", "meeting", "signatory", "doc")
LONG_HINTS = ("address", "office", "detail", "paragraph", "body", "scope", "agenda", "submission", "purpose",
              "enclosures", "instructions", "description")
GROUP_ORDER = ["Entity", "Meeting", "Signatory", "People", "Document", "Other details"]


class GeneratePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        self.fields: dict[str, QWidget] = {}
        self.dirty: set[str] = set()
        self.ctx: dict = {}
        self.results = []
        self._loading = False

        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("Generate", "Choose a template and a client. Green fields come from the Entity Master; "
                                         "red fields still need a value."))
        split = QSplitter(Qt.Horizontal)

        # ---------------- left: what and for whom
        lc, ll = card()
        lc.setMinimumWidth(300)
        lc.setMaximumWidth(360)
        mode_row = QHBoxLayout()
        self.mode = QButtonGroup(self)
        for i, t in enumerate(("Single", "One per person", "Pack")):
            rb = QRadioButton(t)
            self.mode.addButton(rb, i)
            mode_row.addWidget(rb)
        self.mode.button(0).setChecked(True)
        self.mode.idClicked.connect(self.mode_changed)
        ll.addLayout(mode_row)

        self.tsearch = QLineEdit()
        self.tsearch.setPlaceholderText("Find template… (Ctrl+K in Library)")
        self.tsearch.textChanged.connect(self.load_templates)
        ll.addWidget(self.tsearch)
        self.tlist = QListWidget()
        self.tlist.setSpacing(3)
        self.tlist.currentItemChanged.connect(self.template_changed)
        ll.addWidget(self.tlist, 2)
        self.pack = QComboBox()
        self.pack.currentIndexChanged.connect(self.template_changed)
        self.pack.setVisible(False)
        ll.addWidget(self.pack)

        f = QFormLayout()
        self.entity = QComboBox()
        self.entity.currentIndexChanged.connect(self.entity_changed)
        self.meeting = QComboBox()
        self.meeting.currentIndexChanged.connect(self.context_changed)
        self.signatory = QComboBox()
        self.signatory.currentIndexChanged.connect(self.context_changed)
        f.addRow("Client", self.entity)
        f.addRow("Meeting", self.meeting)
        f.addRow("Signatory", self.signatory)
        ll.addLayout(f)
        self.people_lbl = label("Directors to include", "h2")
        ll.addWidget(self.people_lbl)
        self.people = QListWidget()
        self.people.itemChanged.connect(lambda *_: self.context_changed())
        ll.addWidget(self.people, 1)
        split.addWidget(lc)

        # ---------------- middle: dynamic form
        mc, ml = card()
        mh = QHBoxLayout()
        self.form_title = label("Details", "h2")
        mh.addWidget(self.form_title)
        mh.addStretch()
        self.fill_lbl = label("", "muted")
        mh.addWidget(self.fill_lbl)
        ml.addLayout(mh)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.form_host = QWidget()
        self.form_lay = QVBoxLayout(self.form_host)
        self.form_lay.setContentsMargins(0, 0, 6, 0)
        self.scroll.setWidget(self.form_host)
        ml.addWidget(self.scroll, 1)
        self.save_back = QCheckBox("Save changed client / meeting / signatory details back to the Entity Master")
        ml.addWidget(self.save_back)
        split.addWidget(mc)

        # ---------------- right: preview, options, generate
        rc, rl = card()
        rl.addWidget(label("Preview", "h2"))
        self.preview = QTextBrowser()
        rl.addWidget(self.preview, 3)

        opt = QGroupBox("Output")
        ol = QVBoxLayout(opt)
        self.layout_group = QButtonGroup(self)
        from PySide6.QtWidgets import QGridLayout
        lay_grid = QGridLayout()
        for i, (k, t) in enumerate(LAYOUTS.items()):
            rb = QRadioButton(t)
            rb.setProperty("layout", k)
            self.layout_group.addButton(rb, i)
            lay_grid.addWidget(rb, i // 2, i % 2)
        self.layout_group.button(0).setChecked(True)
        ol.addWidget(label("Layout", "muted"))
        ol.addLayout(lay_grid)
        ol.addWidget(label("Format", "muted"))
        chk_grid = QGridLayout()
        self.c_docx = QCheckBox("Word (.docx)")
        self.c_pdf = QCheckBox("PDF")
        self.c_pdfa = QCheckBox("PDF/A (archival)")
        self.c_draft = QCheckBox("DRAFT watermark")
        self.c_draft.setToolTip("Adds a DRAFT watermark to the PDF")
        self.c_pages = QCheckBox("Page X of Y")
        self.c_docx.setChecked(True)
        self.c_pdf.setChecked(True)
        for i, c in enumerate((self.c_docx, self.c_pdf, self.c_pdfa, self.c_draft, self.c_pages)):
            chk_grid.addWidget(c, i // 2, i % 2)
        ol.addLayout(chk_grid)
        rl.addWidget(opt)

        self.gen_btn = button("Generate  (Ctrl+G)", self.generate, "primary")
        self.gen_btn.setMinimumHeight(38)
        self.gen_btn.setShortcut("Ctrl+G")
        rl.addWidget(self.gen_btn)
        self.res_list = QListWidget()
        self.res_list.setMaximumHeight(130)
        self.res_list.itemDoubleClicked.connect(lambda it: open_path(it.data(Qt.UserRole)[1] or
                                                                     it.data(Qt.UserRole)[0]))
        rl.addWidget(self.res_list)
        rr = QHBoxLayout()
        rr.addWidget(button("Open Word", lambda: self._open_res(0)))
        rr.addWidget(button("Open PDF", lambda: self._open_res(1)))
        rr.addWidget(button("Open folder", lambda: self._open_res(2)))
        rl.addLayout(rr)
        rc.setMinimumWidth(380)
        split.addWidget(rc)
        split.setSizes([320, 520, 440])
        lay.addWidget(split, 1)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(450)
        self.timer.timeout.connect(self.update_preview)
        self._pending = {}

    # ================================================================== loading
    def load(self, template_id=None, entity_id=None, meeting_id=None, pack=None, values=None, layout=None, **_):
        self._pending = dict(template_id=template_id, entity_id=entity_id, meeting_id=meeting_id, pack=pack,
                             values=values, layout=layout)
        self.refresh()

    def refresh(self):
        p, self._pending = self._pending, {}
        self._loading = True
        cur_e = p.get("entity_id") or self.entity.currentData()
        self.entity.blockSignals(True)
        self.entity.clear()
        self.entity.addItem("— no client (general letter) —", None)
        for e in self.db.entities():
            self.entity.addItem(e["name"], e["id"])
        if cur_e:
            i = self.entity.findData(cur_e)
            self.entity.setCurrentIndex(max(i, 0))
        elif self.entity.count() > 1:
            self.entity.setCurrentIndex(1)
        self.entity.blockSignals(False)
        self.pack.blockSignals(True)
        self.pack.clear()
        for pk in self.db.packs():
            self.pack.addItem(pk["name"], json.loads(pk["template_ids"] or "[]"))
        self.pack.blockSignals(False)
        if p.get("pack"):
            self.mode.button(2).setChecked(True)
            self.pack.setCurrentIndex(max(self.pack.findText(p["pack"]), 0))
            self.mode_changed(2, reload=False)
        self.load_templates(select=p.get("template_id"))
        self.load_entity_bits(p.get("meeting_id"))
        self._loading = False
        self.rebuild_form(p.get("values"))
        if p.get("layout"):
            for b in self.layout_group.buttons():
                if b.property("layout") == p["layout"]:
                    b.setChecked(True)

    def load_templates(self, *_a, select=None):
        cur = select or (self.tlist.currentItem().data(Qt.UserRole) if self.tlist.currentItem() else None)
        self.tlist.blockSignals(True)
        self.tlist.clear()
        for t in self.db.templates(self.tsearch.text().strip(), status="Approved"):
            it = QListWidgetItem(f"{t['title']}\n{t['category']} · {t['doc_type']}")
            it.setData(Qt.UserRole, t["id"])
            self.tlist.addItem(it)
            if t["id"] == cur:
                self.tlist.setCurrentItem(it)
        if not self.tlist.currentItem() and self.tlist.count():
            self.tlist.setCurrentRow(0)
        self.tlist.blockSignals(False)
        if not self._loading:
            self.template_changed()

    def mode_changed(self, idx, reload=True):
        pack = idx == 2
        self.pack.setVisible(pack)
        self.tlist.setVisible(not pack)
        self.tsearch.setVisible(not pack)
        self.people_lbl.setText("People — one document each" if idx == 1 else "Directors to include")
        self.load_people_list()
        if reload:
            self.template_changed()

    def template_ids(self) -> list[int]:
        if self.mode.checkedId() == 2:
            return list(self.pack.currentData() or [])
        it = self.tlist.currentItem()
        return [it.data(Qt.UserRole)] if it else []

    def template_changed(self, *_):
        if self._loading:
            return
        ids = self.template_ids()
        if len(ids) == 1:
            lay = self.db.get_setting(f"template_layout_{ids[0]}")
            if lay:
                for b in self.layout_group.buttons():
                    if b.property("layout") == lay:
                        b.setChecked(True)
        self.rebuild_form()

    def entity_changed(self, *_):
        if self._loading:
            return
        self.load_entity_bits()
        self.context_changed()

    def load_entity_bits(self, meeting_id=None):
        eid = self.entity.currentData()
        for cb in (self.meeting, self.signatory):
            cb.blockSignals(True)
            cb.clear()
        self.meeting.addItem("— none —", None)
        self.signatory.addItem("— first director —", None)
        if eid:
            for m in self.db.meetings(eid):
                self.meeting.addItem(f"{m['date']}  {m['number'] or ''} {m['type']}", m["id"])
            for p in self.db.entity_people(eid):
                self.signatory.addItem(f"{p['name']} — {p['designation'] or p['role']}", p["link_id"])
            if meeting_id:
                self.meeting.setCurrentIndex(max(self.meeting.findData(meeting_id), 0))
            elif self.meeting.count() > 1:
                self.meeting.setCurrentIndex(1)
        for cb in (self.meeting, self.signatory):
            cb.blockSignals(False)
        self.load_people_list()

    def load_people_list(self):
        eid = self.entity.currentData()
        self.people.blockSignals(True)
        self.people.clear()
        if eid:
            batch = self.mode.checkedId() == 1
            for p in self.db.entity_people(eid):
                is_dir = p["role"] in DIRECTOR_ROLES or p["role"] == "Designated Partner"
                if not batch and not is_dir:
                    continue
                it = QListWidgetItem(f"{p['name']}  ({p['designation'] or p['role']})")
                it.setData(Qt.UserRole, p["link_id"])
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if is_dir else Qt.Unchecked)
                self.people.addItem(it)
        self.people.blockSignals(False)

    def checked_people(self) -> list[int]:
        return [self.people.item(i).data(Qt.UserRole) for i in range(self.people.count())
                if self.people.item(i).checkState() == Qt.Checked]

    # ================================================================== context & form
    def build_ctx(self, overrides=None):
        dir_ids = None if self.mode.checkedId() == 1 else self.checked_people()
        return templater.build_context(self.db, self.entity.currentData(), self.meeting.currentData(),
                                       self.signatory.currentData(), overrides, dir_ids)

    def variables(self):
        seen, out = set(), []
        for tid in self.template_ids():
            t = self.db.template(tid)
            if not t:
                continue
            for v in templater.find_variables(resolve(t["file_path"])):
                if v.key not in seen:
                    seen.add(v.key)
                    out.append(v)
        return out

    def rebuild_form(self, values=None):
        keep = {k: self._value(w) for k, w in self.fields.items() if k in self.dirty or k.startswith("custom.")}
        if values:
            keep.update(values)
            self.dirty |= set(values)
        while self.form_lay.count():
            it = self.form_lay.takeAt(0)
            old = it.widget()
            if old is not None:
                old.hide()
                old.setParent(None)
                old.deleteLater()
        self.fields = {}
        ids = self.template_ids()
        if not ids:
            self.form_lay.addWidget(label("No approved template selected. Approve templates in the Library.",
                                          "muted", True))
            self.preview.clear()
            return
        names = [self.db.template(t)["title"] for t in ids if self.db.template(t)]
        self.form_title.setText(" + ".join(names) if len(names) < 3 else f"{len(names)} templates")
        self.ctx = self.build_ctx()
        groups: dict[str, QFormLayout] = {}
        boxes = {}
        lists = []
        for v in self.variables():
            if "[]" in v.key or v.key in ("directors", "people", "kmp", "partners"):
                lists.append(v.key.split("[")[0])
                continue
            if v.key.startswith(("loop.", "firm.")):
                continue
            g = v.group
            if g not in groups:
                box = QGroupBox(g)
                groups[g] = QFormLayout(box)
                boxes[g] = box
            w = self._make_widget(v)
            self.fields[v.key] = w
            groups[g].addRow(v.label, w)
        for g in GROUP_ORDER + [g for g in boxes if g not in GROUP_ORDER]:
            if g in boxes:
                self.form_lay.addWidget(boxes[g])
        if lists:
            n = len(self.ctx.get("directors", []))
            self.form_lay.addWidget(label(f"Lists used: {', '.join(sorted(set(lists)))} — {n} director(s) from the "
                                          f"master, as ticked on the left.", "muted", True))
        self.form_lay.addStretch()
        self._fill_values(keep)
        self.update_preview()

    def _make_widget(self, v):
        long = any(h in v.key for h in LONG_HINTS)
        if v.key.endswith("date") or any("date" in f for f in v.filters) or v.key.endswith("_date"):
            w = DateLine()
            w.edit.textEdited.connect(lambda *_a, k=v.key: self._edited(k))
            return w
        if v.key.endswith("gender"):
            w = QComboBox()
            w.setEditable(True)
            w.addItems(["", "M", "F"])
            w.currentTextChanged.connect(lambda *_a, k=v.key: self._edited(k))
            return w
        if long:
            w = QPlainTextEdit()
            w.setFixedHeight(64)
            w.textChanged.connect(lambda k=v.key: self._edited(k))
            return w
        w = QLineEdit()
        w.textEdited.connect(lambda *_a, k=v.key: self._edited(k))
        return w

    def _value(self, w):
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text()

    def _set(self, w, val):
        val = "" if val is None else str(val)
        if isinstance(w, QPlainTextEdit):
            w.blockSignals(True)
            w.setPlainText(val)
            w.blockSignals(False)
        elif isinstance(w, QComboBox):
            w.blockSignals(True)
            w.setCurrentText(val)
            w.blockSignals(False)
        else:
            w.setText(val)

    def _style(self, k, w, from_master):
        target = w.edit if isinstance(w, DateLine) else w
        empty = not self._value(w).strip()
        target.setProperty("master", bool(from_master and not empty and k not in self.dirty))
        target.setProperty("missing", empty)
        target.style().unpolish(target)
        target.style().polish(target)

    def _fill_values(self, keep=None):
        keep = keep or {}
        filled = 0
        for k, w in self.fields.items():
            if k in keep:
                self._set(w, keep[k])
                from_master = False
            else:
                val = templater.get_path(self.ctx, k)
                self._set(w, val)
                from_master = k.split(".")[0] in MASTER_ROOTS or k.startswith("person")
            self._style(k, w, from_master)
            filled += bool(self._value(w).strip())
        self.fill_lbl.setText(f"{filled} of {len(self.fields)} filled")

    def _edited(self, key):
        if self._loading:
            return
        self.dirty.add(key)
        w = self.fields.get(key)
        if w:
            self._style(key, w, False)
        self.timer.start()

    def context_changed(self, *_):
        if self._loading:
            return
        self.ctx = self.build_ctx()
        keep = {k: self._value(w) for k, w in self.fields.items() if k in self.dirty or k.startswith("custom.")}
        self._fill_values(keep)
        self.timer.start()

    def overrides(self):
        return {k: self._value(w).strip() for k, w in self.fields.items()}

    def update_preview(self):
        ids = self.template_ids()
        if not ids:
            return
        ctx = self.build_ctx(self.overrides())
        if self.mode.checkedId() == 1:
            ppl = [p for p in ctx.get("people", []) if p["link_id"] in self.checked_people()]
            if ppl:
                ctx["signatory"] = ppl[0]
                ctx["person1"] = ppl[0]
        text = generator.preview_text(self.db, ids[0], ctx)
        body = html.escape(text).replace(html.escape(templater.BLANK),
                                         f"<span style='background:#FDE2E1;color:#B3261E'>{templater.BLANK}</span>")
        note = ""
        if len(ids) > 1:
            note = f"<p style='color:#6B7080'>Previewing the first of {len(ids)} documents in the pack.</p>"
        self.preview.setHtml(note + "<div style='font-family:Cambria,serif;font-size:10.5pt;line-height:140%'>"
                             + body.replace("\n", "<br>") + "</div>")
        filled = sum(bool(self._value(w).strip()) for w in self.fields.values())
        self.fill_lbl.setText(f"{filled} of {len(self.fields)} filled")

    # ================================================================== generate
    def options(self):
        b = self.layout_group.checkedButton()
        return generator.GenOptions(layout=b.property("layout") if b else "letterhead",
                                    make_docx=self.c_docx.isChecked(), make_pdf=self.c_pdf.isChecked(),
                                    pdfa=self.c_pdfa.isChecked(), draft=self.c_draft.isChecked(),
                                    page_numbers=self.c_pages.isChecked())

    def generate(self):
        ids = self.template_ids()
        if not ids:
            warn(self, "Choose a template first.")
            return
        opts = self.options()
        if not (opts.make_docx or opts.make_pdf):
            warn(self, "Tick Word and/or PDF.")
            return
        missing = [k for k, w in self.fields.items() if not self._value(w).strip()]
        if missing:
            from PySide6.QtWidgets import QMessageBox
            r = QMessageBox.question(self, "Empty fields",
                                     f"{len(missing)} field(s) are empty and will print as a blank line:\n\n"
                                     + "\n".join(missing[:12]) + ("\n…" if len(missing) > 12 else "")
                                     + "\n\nGenerate anyway?")
            if r != QMessageBox.Yes:
                return
        if self.save_back.isChecked():
            self._save_back()
        ov = self.overrides()
        ctx = self.build_ctx(ov)
        eid = self.entity.currentData()
        mode = self.mode.checkedId()
        if mode == 1:
            people = [p for p in ctx.get("people", []) if p["link_id"] in self.checked_people()]
            if not people:
                warn(self, "Tick at least one person on the left.")
                return
            fn = lambda: generator.generate_batch(self.db, ids[0], ctx, people, opts, eid)  # noqa: E731
        elif mode == 2:
            fn = lambda: generator.generate_pack(self.db, ids, ctx, opts, eid, self.pack.currentText())  # noqa
        else:
            fn = lambda: ([generator.generate(self.db, ids[0], ctx, opts, eid)], None)  # noqa: E731
        self.gen_btn.setEnabled(False)
        self.gen_btn.setText("Generating…")
        self.worker = Worker(fn)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _done(self, out):
        results, combo = out
        self.gen_btn.setEnabled(True)
        self.gen_btn.setText("Generate  (Ctrl+G)")
        self.res_list.clear()
        warnings = []
        for r in results:
            it = QListWidgetItem(f"✓ {r.title}" + ("  (PDF)" if r.pdf else "") + ("  (Word)" if r.docx else ""))
            it.setData(Qt.UserRole, (str(r.docx or ""), str(r.pdf or ""), str((r.pdf or r.docx).parent)
                                     if (r.pdf or r.docx) else ""))
            self.res_list.addItem(it)
            warnings += [f"{r.title}: {w}" for w in r.warnings]
        if combo:
            it = QListWidgetItem(f"✓ Combined PDF with bookmarks")
            it.setData(Qt.UserRole, ("", str(combo), str(combo.parent)))
            self.res_list.addItem(it)
        self.res_list.setCurrentRow(0)
        self.win.notify(f"Generated {len(results)} document(s)")
        if warnings:
            warn(self, "Done, with notes:\n\n" + "\n".join(dict.fromkeys(warnings)))

    def _failed(self, msg):
        self.gen_btn.setEnabled(True)
        self.gen_btn.setText("Generate  (Ctrl+G)")
        warn(self, f"Generation failed:\n\n{msg}")

    def _open_res(self, which):
        it = self.res_list.currentItem()
        if not it:
            return
        paths3 = it.data(Qt.UserRole)
        if which == 2:
            open_folder(paths3[2])
        else:
            open_path(paths3[which] or paths3[1 - which])

    def _save_back(self):
        from ..db import ENTITY_FIELDS, MEETING_FIELDS, PERSON_FIELDS
        eid = self.entity.currentData()
        ov = self.overrides()
        if eid:
            e_cols = {f for f, _ in ENTITY_FIELDS}
            upd = {k.split(".", 1)[1]: v for k, v in ov.items()
                   if k.startswith("entity.") and k in self.dirty and k.split(".", 1)[1] in e_cols}
            if upd:
                self.db.save_entity({**self.db.entity(eid), **upd})
        mid = self.meeting.currentData()
        if mid:
            m_cols = {f for f, _ in MEETING_FIELDS}
            upd = {k.split(".", 1)[1]: v for k, v in ov.items()
                   if k.startswith("meeting.") and k in self.dirty and k.split(".", 1)[1] in m_cols}
            if upd:
                row = self.db.one("SELECT * FROM meetings WHERE id=?", (mid,))
                self.db.save_meeting({**row, **upd})
        sig = self.ctx.get("signatory") or {}
        if sig.get("link_id"):
            person = next((p for p in self.db.entity_people(eid) if p["link_id"] == sig["link_id"]), None)
            p_cols = {f for f, _ in PERSON_FIELDS}
            upd = {k.split(".", 1)[1]: v for k, v in ov.items()
                   if k.startswith("signatory.") and k in self.dirty and k.split(".", 1)[1] in p_cols}
            if person and upd:
                self.db.save_person({**{k: person.get(k) for k in p_cols}, "id": person["id"], **upd})
        self.dirty.clear()

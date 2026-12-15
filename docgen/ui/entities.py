"""Entity Master: companies / LLPs / IFSC units, their people, meetings, letterhead and documents."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QComboBox, QSplitter, QListWidget,
                               QListWidgetItem, QTabWidget, QFormLayout, QDialog, QDialogButtonBox,
                               QPlainTextEdit, QScrollArea, QFileDialog)

from .. import db as D
from ..docxutil import resolve
from .widgets import (page, header, card, label, button, table, fill_table, selected_id, info, warn, ask,
                      open_path, DateLine)

LONG = {"registered_office", "corporate_office", "notes", "address"}
DATES = {"incorporation_date", "dob", "appointment_date", "cessation_date", "date"}


def make_field(key, value=""):
    if key in LONG:
        w = QPlainTextEdit(value or "")
        w.setFixedHeight(58)
        return w
    if key in DATES:
        return DateLine(value or "")
    if key == "type":
        w = QComboBox()
        w.setEditable(True)
        w.addItems(D.ENTITY_TYPES)
        w.setCurrentText(value or "Private Limited")
        return w
    if key == "gender":
        w = QComboBox()
        w.addItems(["", "M", "F", "Other"])
        w.setCurrentText(value or "")
        return w
    w = QLineEdit(value or "")
    if key in ("cin", "pan", "tan", "gstin", "llpin"):
        w.textEdited.connect(lambda t, w=w: (w.setText(t.upper()), w.setCursorPosition(len(t))))
    return w


def field_value(w):
    if isinstance(w, QPlainTextEdit):
        return w.toPlainText().strip()
    if isinstance(w, QComboBox):
        return w.currentText().strip()
    return w.text().strip()


class PersonDialog(QDialog):
    def __init__(self, parent, db, row=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Person and role")
        self.setMinimumWidth(560)
        row = row or {}
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.existing = QComboBox()
        self.existing.addItem("— new person —", None)
        for p in db.persons():
            self.existing.addItem(f"{p['name']}  {('(DIN ' + p['din'] + ')') if p['din'] else ''}", p["id"])
        if row.get("id"):
            self.existing.setCurrentIndex(self.existing.findData(row["id"]))
        self.existing.currentIndexChanged.connect(self._pick)
        f.addRow("Existing person", self.existing)
        self.fields = {}
        for k, lbl in D.PERSON_FIELDS:
            self.fields[k] = make_field(k, row.get(k))
            f.addRow(lbl, self.fields[k])
        self.role = QComboBox()
        self.role.setEditable(True)
        self.role.addItems(D.ROLES)
        self.role.setCurrentText(row.get("role") or "Director")
        self.designation = QLineEdit(row.get("designation") or "")
        self.designation.setPlaceholderText("as printed under the signature, e.g. Managing Director")
        self.appointed = DateLine(row.get("appointment_date") or "")
        self.ceased = DateLine(row.get("cessation_date") or "")
        self.share = QLineEdit(row.get("shareholding") or "")
        f.addRow("Role in this entity", self.role)
        f.addRow("Designation", self.designation)
        f.addRow("Date of appointment", self.appointed)
        f.addRow("Date of cessation", self.ceased)
        f.addRow("Shareholding", self.share)
        sc = QScrollArea()
        inner = QWidget()
        inner.setLayout(f)
        sc.setWidget(inner)
        sc.setWidgetResizable(True)
        v.addWidget(sc)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.resize(600, 680)

    def _pick(self):
        pid = self.existing.currentData()
        p = self.db.person(pid) if pid else {}
        for k, w in self.fields.items():
            val = (p or {}).get(k) or ""
            if isinstance(w, QPlainTextEdit):
                w.setPlainText(val)
            elif isinstance(w, QComboBox):
                w.setCurrentText(val)
            else:
                w.setText(val)

    def _ok(self):
        if not field_value(self.fields["name"]):
            warn(self, "Name is required.")
            return
        din = field_value(self.fields["din"])
        if din and (not din.isdigit() or len(din) != 8):
            if not ask(self, "A DIN / DPIN is normally 8 digits. Save anyway?"):
                return
        self.accept()

    def values(self):
        p = {k: field_value(w) for k, w in self.fields.items()}
        if self.existing.currentData():
            p["id"] = self.existing.currentData()
        link = dict(role=self.role.currentText().strip(), designation=self.designation.text().strip(),
                    appointment_date=self.appointed.text().strip(), cessation_date=self.ceased.text().strip(),
                    shareholding=self.share.text().strip())
        return p, link


class MeetingDialog(QDialog):
    def __init__(self, parent, row=None):
        super().__init__(parent)
        self.setWindowTitle("Meeting")
        self.setMinimumWidth(480)
        row = row or {}
        f = QFormLayout(self)
        self.f = {}
        for k, lbl in D.MEETING_FIELDS:
            if k == "type":
                w = QComboBox()
                w.setEditable(True)
                w.addItems(D.MEETING_TYPES)
                w.setCurrentText(row.get("type") or "Board Meeting")
            elif k == "mode":
                w = QComboBox()
                w.setEditable(True)
                w.addItems(["In person", "Through video conferencing", "Hybrid (in person and VC)"])
                w.setCurrentText(row.get("mode") or "In person")
            elif k == "date":
                w = DateLine(row.get("date") or "")
            else:
                w = QLineEdit(row.get(k) or "")
            self.f[k] = w
            f.addRow(lbl, w)
        self.f["number"].setPlaceholderText("e.g. 3rd, or 3rd/2026-27")
        self.f["time"].setPlaceholderText("e.g. 11:00 A.M.")
        self.f["venue"].setPlaceholderText("e.g. the Registered Office of the Company")
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self):
        return {k: field_value(w) if not isinstance(w, DateLine) else w.text().strip() for k, w in self.f.items()}


class EntitiesPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        self.eid = None
        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("Entity Master", "Enter each client once. Every template fills itself from here."))

        split = QSplitter(Qt.Horizontal)
        lc, ll = card()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name or CIN…")
        self.search.textChanged.connect(self.refresh)
        ll.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self.select)
        ll.addWidget(self.list, 1)
        r = QHBoxLayout()
        r.addWidget(button("+ New client", self.new, "primary"))
        r.addWidget(button("Delete", self.delete, "danger"))
        ll.addLayout(r)
        lc.setMaximumWidth(320)
        split.addWidget(lc)

        self.tabs = QTabWidget()
        # details
        det = QWidget()
        dv = QVBoxLayout(det)
        form = QFormLayout()
        self.fields = {}
        for k, lbl in D.ENTITY_FIELDS:
            self.fields[k] = make_field(k)
            form.addRow(lbl, self.fields[k])
        inner = QWidget()
        inner.setLayout(form)
        sc = QScrollArea()
        sc.setWidget(inner)
        sc.setWidgetResizable(True)
        dv.addWidget(sc, 1)
        db_ = QHBoxLayout()
        db_.addStretch()
        db_.addWidget(button("New document for this client", self.new_doc))
        db_.addWidget(button("Save details", self.save, "primary"))
        dv.addLayout(db_)
        self.tabs.addTab(det, "Details")

        # people
        pw = QWidget()
        pv = QVBoxLayout(pw)
        self.ptbl = table(["Name", "Role", "Designation", "DIN / DPIN", "PAN", "Appointed", "Ceased"], 0)
        self.ptbl.doubleClicked.connect(self.edit_person)
        pv.addWidget(self.ptbl)
        pr = QHBoxLayout()
        self.show_ceased = QComboBox()
        self.show_ceased.addItems(["Current only", "Include ceased"])
        self.show_ceased.currentIndexChanged.connect(self.load_people)
        pr.addWidget(self.show_ceased)
        pr.addStretch()
        pr.addWidget(button("+ Add person", self.add_person, "primary"))
        pr.addWidget(button("Edit", self.edit_person))
        pr.addWidget(button("Remove from entity", self.remove_person, "danger"))
        pv.addLayout(pr)
        self.tabs.addTab(pw, "People && roles")

        # meetings
        mw = QWidget()
        mv = QVBoxLayout(mw)
        self.mtbl = table(["Date", "Type", "No.", "Time", "Venue", "Mode"], 4)
        self.mtbl.doubleClicked.connect(self.edit_meeting)
        mv.addWidget(self.mtbl)
        mr = QHBoxLayout()
        mr.addStretch()
        mr.addWidget(button("+ Add meeting", self.add_meeting, "primary"))
        mr.addWidget(button("Edit", self.edit_meeting))
        mr.addWidget(button("Generate for this meeting", self.gen_meeting))
        mr.addWidget(button("Delete", self.del_meeting, "danger"))
        mv.addLayout(mr)
        self.tabs.addTab(mw, "Meetings")

        # letterhead
        lw = QWidget()
        lv = QVBoxLayout(lw)
        lv.addWidget(label("Letterhead used when you generate with 'Client letterhead'. If none is set, the generic "
                           "auto-filled letterhead (name, CIN and registered office from this record) is used.",
                           "muted", True))
        self.lh = QComboBox()
        lv.addWidget(self.lh)
        lr = QHBoxLayout()
        lr.addWidget(button("Upload this client's letterhead (.docx)…", self.upload_lh))
        lr.addWidget(button("Open selected", lambda: self.lh.currentData() and open_path(
            resolve(self.db.letterhead(self.lh.currentData())["file_path"]))))
        lr.addStretch()
        lr.addWidget(button("Save choice", self.save_lh, "primary"))
        lv.addLayout(lr)
        lv.addStretch()
        self.tabs.addTab(lw, "Letterhead")

        # documents
        gw = QWidget()
        gv = QVBoxLayout(gw)
        self.gtbl = table(["Document", "Created", "Layout", "File"], 0)
        self.gtbl.doubleClicked.connect(self.open_doc)
        gv.addWidget(self.gtbl)
        self.tabs.addTab(gw, "Documents")

        split.addWidget(self.tabs)
        split.setSizes([300, 900])
        lay.addWidget(split, 1)
        self._new_pending = False

    # ------------------------------------------------------------------
    def load(self, new=False, entity_id=None, **_):
        if new:
            self._new_pending = True
        if entity_id:
            self.refresh()
            self._select_id(entity_id)

    def refresh(self):
        cur = self.eid
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.db.entities(self.search.text().strip()):
            it = QListWidgetItem(f"{e['name']}\n{e['cin'] or e['llpin'] or e['type'] or ''}")
            it.setData(Qt.UserRole, e["id"])
            self.list.addItem(it)
        self.list.blockSignals(False)
        if self._new_pending:
            self._new_pending = False
            self.new()
        elif cur:
            self._select_id(cur)
        elif self.list.count():
            self.list.setCurrentRow(0)

    def _select_id(self, eid):
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == eid:
                self.list.setCurrentRow(i)
                return

    def select(self, item, _prev=None):
        if not item:
            return
        self.eid = item.data(Qt.UserRole)
        e = self.db.entity(self.eid) or {}
        for k, w in self.fields.items():
            val = e.get(k) or ""
            if isinstance(w, QPlainTextEdit):
                w.setPlainText(val)
            elif isinstance(w, QComboBox):
                w.setCurrentText(val)
            else:
                w.setText(val)
        self.load_people()
        self.load_meetings()
        self.load_lh(e)
        self.load_docs()

    def new(self):
        self.eid = None
        self.list.clearSelection()
        for w in self.fields.values():
            if isinstance(w, QPlainTextEdit):
                w.clear()
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(0)
            else:
                w.setText("")
        for t in (self.ptbl, self.mtbl, self.gtbl):
            t.setRowCount(0)
        self.tabs.setCurrentIndex(0)
        self.fields["name"].setFocus()

    def save(self):
        data = {k: field_value(w) if not isinstance(w, DateLine) else w.text().strip()
                for k, w in self.fields.items()}
        if not data["name"]:
            warn(self, "Name is required.")
            return
        from ..detector import PATTERNS
        import re
        if data["cin"] and not re.fullmatch(PATTERNS[0][1].strip("\\b"), data["cin"]):
            if not ask(self, "The CIN does not match the usual 21-character format. Save anyway?"):
                return
        data["id"] = self.eid
        self.eid = self.db.save_entity(data)
        self.refresh()
        self.win.notify(f"Saved {data['name']}")

    def delete(self):
        if self.eid and ask(self, "Delete this client, its people links and meetings? Generated documents on disk "
                                  "are not deleted."):
            self.db.delete_entity(self.eid)
            self.eid = None
            self.refresh()

    def new_doc(self):
        if self.eid:
            self.win.go("generate", entity_id=self.eid)

    # people
    def load_people(self):
        if not self.eid:
            return
        rows = self.db.entity_people(self.eid, self.show_ceased.currentIndex() == 0)
        fill_table(self.ptbl, [[r["name"], r["role"], r["designation"], r["din"], r["pan"], r["appointment_date"],
                                r["cessation_date"]] for r in rows], [r["link_id"] for r in rows])

    def add_person(self):
        if not self.eid:
            warn(self, "Save the client details first.")
            return
        dlg = PersonDialog(self, self.db)
        if dlg.exec():
            p, link = dlg.values()
            pid = self.db.save_person(p)
            self.db.link_person(self.eid, pid, **link)
            self.load_people()

    def edit_person(self):
        lid = selected_id(self.ptbl)
        if not lid:
            return
        row = next((r for r in self.db.entity_people(self.eid, False) if r["link_id"] == lid), None)
        dlg = PersonDialog(self, self.db, row)
        if dlg.exec():
            p, link = dlg.values()
            p.setdefault("id", row["id"])
            pid = self.db.save_person(p)
            self.db.link_person(self.eid, pid, link_id=lid, **link)
            self.load_people()

    def remove_person(self):
        lid = selected_id(self.ptbl)
        if lid and ask(self, "Remove this person's role from the entity? (Tip: to record a resignation, edit the "
                             "person and fill the cessation date instead.)"):
            self.db.unlink_person(lid)
            self.load_people()

    # meetings
    def load_meetings(self):
        if not self.eid:
            return
        rows = self.db.meetings(self.eid)
        fill_table(self.mtbl, [[r["date"], r["type"], r["number"], r["time"], r["venue"], r["mode"]] for r in rows],
                   [r["id"] for r in rows])

    def add_meeting(self):
        if not self.eid:
            warn(self, "Save the client details first.")
            return
        dlg = MeetingDialog(self)
        if dlg.exec():
            self.db.save_meeting({**dlg.values(), "entity_id": self.eid})
            self.load_meetings()

    def edit_meeting(self):
        mid = selected_id(self.mtbl)
        if not mid:
            return
        row = self.db.one("SELECT * FROM meetings WHERE id=?", (mid,))
        dlg = MeetingDialog(self, row)
        if dlg.exec():
            self.db.save_meeting({**dlg.values(), "entity_id": self.eid, "id": mid})
            self.load_meetings()

    def del_meeting(self):
        mid = selected_id(self.mtbl)
        if mid and ask(self, "Delete this meeting?"):
            self.db.delete_meeting(mid)
            self.load_meetings()

    def gen_meeting(self):
        mid = selected_id(self.mtbl)
        if mid:
            self.win.go("generate", entity_id=self.eid, meeting_id=mid)

    # letterhead
    def load_lh(self, e):
        self.lh.clear()
        self.lh.addItem("Generic client letterhead (auto-filled)", None)
        for l in self.db.letterheads():
            if l["entity_id"] == self.eid:
                self.lh.addItem(l["name"], l["id"])
        if e.get("letterhead_id"):
            i = self.lh.findData(e["letterhead_id"])
            if i >= 0:
                self.lh.setCurrentIndex(i)

    def upload_lh(self):
        if not self.eid:
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Client letterhead (Word file with header/footer)", "",
                                            "Word (*.docx)")
        if fn:
            e = self.db.entity(self.eid)
            lid = self.db.add_letterhead(f"{e['name']} letterhead", Path(fn), self.eid, 1)
            self.db.exec("UPDATE entities SET letterhead_id=? WHERE id=?", (lid, self.eid))
            self.load_lh(self.db.entity(self.eid))
            info(self, "Letterhead saved. Only its header and footer are used; its body text is ignored.")

    def save_lh(self):
        if self.eid:
            self.db.exec("UPDATE entities SET letterhead_id=? WHERE id=?", (self.lh.currentData(), self.eid))
            self.win.notify("Letterhead choice saved")

    # documents
    def load_docs(self):
        rows = self.db.q("SELECT * FROM generated WHERE entity_id=? ORDER BY id DESC", (self.eid,))
        fill_table(self.gtbl, [[r["title"], r["created_at"][:16], r["layout"],
                                Path(r["pdf_path"] or r["docx_path"] or "").name] for r in rows],
                   [r["pdf_path"] or r["docx_path"] for r in rows])

    def open_doc(self):
        p = selected_id(self.gtbl)
        if p:
            open_path(p)

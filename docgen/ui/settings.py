"""Settings: folders, PDF engine, branding, letterheads, packs, AI assist, backup, about."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QComboBox, QFormLayout, QGroupBox,
                               QCheckBox, QFileDialog, QScrollArea, QLabel, QDoubleSpinBox, QDialog,
                               QListWidget, QListWidgetItem, QDialogButtonBox, QInputDialog)

from .. import APP_NAME, APP_VERSION, FIRM_NAME, FIRM_WEBSITE, FIRM_EMAIL, layout, paths
from ..ai_assist import DEFAULT_MODEL
from ..docxutil import resolve, soffice_path
from ..exporter import word_available
from .widgets import (page, header, label, button, table, fill_table, selected_id, info, warn, ask, open_path,
                      logo_pixmap)


class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        outer, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(outer)
        lay.addWidget(header("Settings"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 8, 0)
        sc.setWidget(host)
        lay.addWidget(sc, 1)

        # general
        g = QGroupBox("Documents")
        f = QFormLayout(g)
        self.out_dir = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.out_dir)
        row.addWidget(button("Browse…", lambda: self._pick_dir(self.out_dir)))
        f.addRow("Save generated documents in", row)
        f.addRow("", label("Files are filed as  <folder>\\<Client>\\FY 2026-27\\<Category>\\", "muted"))
        self.place = QLineEdit()
        f.addRow("Default place (for 'Place:')", self.place)
        v.addWidget(g)

        # pdf
        g = QGroupBox("PDF")
        f = QFormLayout(g)
        self.engine = QComboBox()
        self.engine.addItems(["auto", "word", "libreoffice"])
        f.addRow("Conversion engine", self.engine)
        f.addRow("Detected", label(f"Microsoft Word: {'yes' if word_available() else 'no'}   ·   "
                                   f"LibreOffice: {'yes' if soffice_path() else 'no'}", "muted"))
        self.pp_top = QDoubleSpinBox()
        self.pp_top.setRange(0.3, 4)
        self.pp_top.setSuffix(" in")
        self.pp_bottom = QDoubleSpinBox()
        self.pp_bottom.setRange(0.3, 4)
        self.pp_bottom.setSuffix(" in")
        f.addRow("Pre-printed stationery: top space", self.pp_top)
        f.addRow("Pre-printed stationery: bottom space", self.pp_bottom)
        self.size_limit = QDoubleSpinBox()
        self.size_limit.setRange(0, 100)
        self.size_limit.setSuffix(" MB  (0 = off)")
        f.addRow("Warn if PDF is larger than", self.size_limit)
        v.addWidget(g)

        # branding & letterheads
        g = QGroupBox("Branding and letterheads")
        gl = QVBoxLayout(g)
        br = QHBoxLayout()
        self.logo_lbl = QLabel()
        br.addWidget(self.logo_lbl)
        br.addWidget(label("RRBP logo used in the app and on the RRBP letterhead. Pick the logo file from your "
                           "'RRBP Brand' folder.", "muted", True), 1)
        br.addWidget(button("Change logo…", self.change_logo))
        br.addWidget(button("Rebuild RRBP letterhead", self.rebuild_firm_lh))
        gl.addLayout(br)
        self.lh_tbl = table(["Letterhead", "Client", "Default"], 0)
        self.lh_tbl.setMaximumHeight(170)
        self.lh_tbl.doubleClicked.connect(self.open_lh)
        gl.addWidget(self.lh_tbl)
        lr = QHBoxLayout()
        lr.addWidget(button("Add firm / general letterhead (.docx)…", self.add_lh))
        lr.addWidget(button("Open", self.open_lh))
        lr.addWidget(button("Make default RRBP letterhead", self.default_lh))
        lr.addWidget(button("Delete", self.del_lh, "danger"))
        lr.addStretch()
        gl.addLayout(lr)
        v.addWidget(g)

        # packs
        g = QGroupBox("Document packs")
        gl = QVBoxLayout(g)
        gl.addWidget(label("A pack generates several templates at once from the same data, plus one combined PDF.",
                           "muted", True))
        self.pack_tbl = table(["Pack", "Templates"], 1)
        self.pack_tbl.setMaximumHeight(140)
        gl.addWidget(self.pack_tbl)
        pr = QHBoxLayout()
        pr.addWidget(button("New pack…", lambda: self.edit_pack(None)))
        pr.addWidget(button("Edit", lambda: self.edit_pack(selected_id(self.pack_tbl))))
        pr.addWidget(button("Delete", self.del_pack, "danger"))
        pr.addStretch()
        gl.addLayout(pr)
        v.addWidget(g)

        # AI
        g = QGroupBox("AI assist (optional)")
        f = QFormLayout(g)
        self.ai_on = QCheckBox("Allow Template Studio to ask Claude for extra variables")
        f.addRow(self.ai_on)
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.setPlaceholderText("sk-ant-…  (from console.anthropic.com)")
        f.addRow("Anthropic API key", self.ai_key)
        self.ai_model = QLineEdit()
        f.addRow("Model", self.ai_model)
        f.addRow(label("Only the sample's text is sent, with CIN, PAN, DIN, names, addresses, emails and phone "
                       "numbers masked first. Each request is recorded in the audit log. Client master data is "
                       "never sent.", "muted", True))
        v.addWidget(g)

        # backup
        g = QGroupBox("Backup")
        f = QFormLayout(g)
        self.bk_dir = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.bk_dir)
        row.addWidget(button("Browse…", lambda: self._pick_dir(self.bk_dir)))
        f.addRow("Backup folder (NAS / OneDrive)", row)
        self.bk_auto = QCheckBox("Back up automatically once a day when the app opens")
        f.addRow(self.bk_auto)
        self.bk_last = label("", "muted")
        f.addRow("Last backup", self.bk_last)
        row2 = QHBoxLayout()
        row2.addWidget(button("Back up now", self.backup_now))
        row2.addWidget(button("Restore from backup…", self.restore))
        row2.addWidget(button("Open data folder", lambda: open_path(paths.data_dir())))
        row2.addStretch()
        f.addRow(row2)
        f.addRow(label("Keeps 30 daily and 12 monthly backups. The database, templates, letterheads and logo are "
                       "included; generated documents stay in your output folder.", "muted", True))
        v.addWidget(g)

        # about
        g = QGroupBox("About")
        gl = QVBoxLayout(g)
        gl.addWidget(label(f"<b>{APP_NAME}</b> v{APP_VERSION}<br>{FIRM_NAME} · "
                           f"<a href='https://{FIRM_WEBSITE}'>{FIRM_WEBSITE}</a> · {FIRM_EMAIL}<br>"
                           f"Data folder: {paths.data_dir()}", wrap=True))
        gl.itemAt(0).widget().setOpenExternalLinks(True)
        v.addWidget(g)
        v.addStretch()

        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(button("Save settings", self.save, "primary"))
        lay.addLayout(bar)

    # ------------------------------------------------------------------
    def refresh(self):
        s = self.db.get_setting
        self.out_dir.setText(s("output_dir", str(paths.default_output_dir())))
        self.place.setText(s("default_place", "Ahmedabad"))
        self.engine.setCurrentText(s("pdf_engine", "auto"))
        self.pp_top.setValue(self.db.num_setting("preprinted_top", 1.9))
        self.pp_bottom.setValue(self.db.num_setting("preprinted_bottom", 1.2))
        self.size_limit.setValue(self.db.num_setting("pdf_size_limit_mb", 0))
        self.ai_on.setChecked(s("ai_enabled", "0") == "1")
        self.ai_key.setText(s("ai_key", ""))
        self.ai_model.setText(s("ai_model", DEFAULT_MODEL))
        self.bk_dir.setText(s("backup_dir", ""))
        self.bk_auto.setChecked(s("auto_backup", "1") == "1")
        self.bk_last.setText(s("last_backup", "never"))
        self.logo_lbl.setPixmap(logo_pixmap(48, on_dark=False))
        lhs = self.db.letterheads()
        fill_table(self.lh_tbl, [[l["name"], l["entity_name"] or "(firm / general)", "✓" if l["is_default"] else ""]
                                 for l in lhs], [l["id"] for l in lhs])
        packs = self.db.packs()
        names = {t["id"]: t["title"] for t in self.db.templates()}
        fill_table(self.pack_tbl, [[p["name"], ", ".join(names.get(i, "?") for i in json.loads(p["template_ids"]))]
                                   for p in packs], [p["id"] for p in packs])

    def save(self):
        st = self.db.set_setting
        st("output_dir", self.out_dir.text().strip())
        st("default_place", self.place.text().strip())
        st("pdf_engine", self.engine.currentText())
        st("preprinted_top", str(self.pp_top.value()))
        st("preprinted_bottom", str(self.pp_bottom.value()))
        st("pdf_size_limit_mb", str(self.size_limit.value()))
        st("ai_enabled", "1" if self.ai_on.isChecked() else "0")
        st("ai_key", self.ai_key.text().strip())
        st("ai_model", self.ai_model.text().strip() or DEFAULT_MODEL)
        st("backup_dir", self.bk_dir.text().strip())
        st("auto_backup", "1" if self.bk_auto.isChecked() else "0")
        self.db.audit("settings.save", "")
        self.win.notify("Settings saved")

    def _pick_dir(self, edit):
        d = QFileDialog.getExistingDirectory(self, "Choose folder", edit.text())
        if d:
            edit.setText(d)

    # branding
    def change_logo(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Choose the RRBP logo", "", "Images (*.png *.jpg *.jpeg)")
        if not fn:
            return
        dest = paths.sub("branding") / "logo.png"
        try:
            from PIL import Image
            Image.open(fn).convert("RGBA").save(dest)
        except Exception:
            shutil.copy2(fn, dest)
        self.win.refresh_branding()
        self.refresh()
        if ask(self, "Logo updated. Rebuild the RRBP letterhead with the new logo now?"):
            self.rebuild_firm_lh()

    def rebuild_firm_lh(self):
        tmp = paths.sub("tmp") / "rrbp_letterhead.docx"
        layout.build_firm_letterhead(tmp)
        fl = self.db.one("SELECT * FROM letterheads WHERE name LIKE 'RRBP Advisors letterhead%' LIMIT 1")
        if fl:
            shutil.copy2(tmp, resolve(fl["file_path"]))
        else:
            self.db.add_letterhead("RRBP Advisors letterhead", tmp, None, 1)
        self.refresh()
        info(self, "RRBP letterhead rebuilt with the current logo, offices and www.rrbp.in footer.")

    # letterheads
    def add_lh(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Letterhead (Word file with header/footer)", "", "Word (*.docx)")
        if fn:
            name, ok = QInputDialog.getText(self, "Name", "Name for this letterhead:", text=Path(fn).stem)
            if ok:
                self.db.add_letterhead(name, Path(fn), None, 0)
                self.refresh()

    def open_lh(self):
        lid = selected_id(self.lh_tbl)
        if lid:
            open_path(resolve(self.db.letterhead(lid)["file_path"]))

    def default_lh(self):
        lid = selected_id(self.lh_tbl)
        if lid:
            self.db.exec("UPDATE letterheads SET is_default=0 WHERE entity_id IS NULL")
            self.db.exec("UPDATE letterheads SET is_default=1 WHERE id=?", (lid,))
            self.refresh()

    def del_lh(self):
        lid = selected_id(self.lh_tbl)
        if lid and ask(self, "Delete this letterhead?"):
            self.db.delete_letterhead(lid)
            self.refresh()

    # packs
    def edit_pack(self, pid):
        pack = self.db.one("SELECT * FROM packs WHERE id=?", (pid,)) if pid else None
        chosen = set(json.loads(pack["template_ids"])) if pack else set()
        dlg = QDialog(self)
        dlg.setWindowTitle("Document pack")
        dlg.resize(460, 520)
        v = QVBoxLayout(dlg)
        name = QLineEdit(pack["name"] if pack else "")
        name.setPlaceholderText("e.g. Bank account opening set")
        v.addWidget(name)
        lst = QListWidget()
        for t in self.db.templates(status="Approved"):
            it = QListWidgetItem(t["title"])
            it.setData(Qt.UserRole, t["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if t["id"] in chosen else Qt.Unchecked)
            lst.addItem(it)
        v.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() and name.text().strip():
            ids = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())
                   if lst.item(i).checkState() == Qt.Checked]
            self.db.save_pack(name.text().strip(), ids, pid)
            self.refresh()

    def del_pack(self):
        pid = selected_id(self.pack_tbl)
        if pid and ask(self, "Delete this pack? Templates are not affected."):
            self.db.exec("DELETE FROM packs WHERE id=?", (pid,))
            self.refresh()

    # backup
    def backup_now(self):
        folder = self.bk_dir.text().strip()
        if not folder:
            warn(self, "Choose a backup folder first.")
            return
        self.save()
        out = self.db.backup(folder)
        self.refresh()
        info(self, f"Backup saved:\n{out}")

    def restore(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Choose a backup", self.bk_dir.text(), "Backup (*.zip)")
        if fn and ask(self, "Restore replaces the current database, templates and letterheads with the backup. "
                            "Continue?"):
            self.db.restore(Path(fn))
            info(self, "Restored. The app will refresh now.")
            self.refresh()

"""History & Audit: every generated document, re-open / regenerate / verify; full audit log."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QLineEdit, QTabWidget

from .. import exporter
from .widgets import page, header, button, table, fill_table, selected_id, info, warn, open_path, open_folder


def flatten(d: dict) -> dict:
    out = {}
    for ns, vals in (d or {}).items():
        if isinstance(vals, dict):
            for k, v in vals.items():
                if isinstance(v, (str, int, float)) and k not in ("id", "entity_id", "link_id", "created_at"):
                    out[f"{ns}.{k}"] = str(v)
    return out


class HistoryPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("History & Audit", "Every document generated, with the template version and data used."))
        tabs = QTabWidget()

        gw = QWidget()
        gv = QVBoxLayout(gw)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search document or client…")
        self.search.textChanged.connect(self.refresh)
        bar.addWidget(self.search, 1)
        gv.addLayout(bar)
        self.tbl = table(["#", "Created", "Document", "Client", "Template ver.", "Layout", "By", "Files"], 2)
        self.tbl.doubleClicked.connect(lambda: self._open("pdf"))
        gv.addWidget(self.tbl, 1)
        br = QHBoxLayout()
        br.addWidget(button("Open Word", lambda: self._open("docx")))
        br.addWidget(button("Open PDF", lambda: self._open("pdf")))
        br.addWidget(button("Open folder", lambda: self._open("folder")))
        br.addStretch()
        br.addWidget(button("Verify PDF is unchanged", self.verify,
                            tip="Compares the file's SHA-256 fingerprint with the one stored at generation"))
        br.addWidget(button("Regenerate with same data", self.regenerate, "primary"))
        gv.addLayout(br)
        tabs.addTab(gw, "Generated documents")

        aw = QWidget()
        av = QVBoxLayout(aw)
        self.atbl = table(["When", "User", "Action", "Detail"], 3)
        av.addWidget(self.atbl)
        tabs.addTab(aw, "Audit log")
        lay.addWidget(tabs, 1)

    def refresh(self):
        rows = self.db.history(self.search.text().strip())
        fill_table(self.tbl, [[r["id"], r["created_at"][:16], r["title"], r["entity_name"] or "",
                               f"v{r['version_no']}", r["layout"], r["user"],
                               " + ".join(x for x, p in (("DOCX", r["docx_path"]), ("PDF", r["pdf_path"])) if p)]
                              for r in rows], [r["id"] for r in rows])
        a = self.db.audit_entries()
        fill_table(self.atbl, [[r["ts"], r["user"], r["action"], r["detail"]] for r in a])

    def _row(self):
        gid = selected_id(self.tbl)
        return self.db.one("SELECT * FROM generated WHERE id=?", (gid,)) if gid else None

    def _open(self, what):
        r = self._row()
        if not r:
            return
        p = {"docx": r["docx_path"] or r["pdf_path"], "pdf": r["pdf_path"] or r["docx_path"]}.get(what)
        if what == "folder":
            open_folder(r["pdf_path"] or r["docx_path"])
        elif p and Path(p).exists():
            open_path(p)
        else:
            warn(self, "The file is no longer at its saved location.")

    def verify(self):
        r = self._row()
        if not r:
            return
        p = r["pdf_path"] or r["docx_path"]
        if not p or not Path(p).exists():
            warn(self, "File not found at its saved location.")
            return
        same = exporter.sha256(Path(p)) == r["sha256"]
        (info if same else warn)(self, "✓ The file is exactly as issued." if same else
                                 "⚠ The file has been changed since it was generated.")

    def regenerate(self):
        r = self._row()
        if not r:
            return
        vals = flatten(json.loads(r["values_json"] or "{}"))
        self.win.go("generate", template_id=r["template_id"], entity_id=r["entity_id"], values=vals,
                    layout=r["layout"])

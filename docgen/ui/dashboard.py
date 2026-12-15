"""Dashboard: counts, quick actions, recent documents, upcoming meetings, templates to review."""
from __future__ import annotations

from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QGridLayout

from .. import formatters as F
from .widgets import page, header, card, label, button, table, fill_table, selected_id, open_path


class DashboardPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.db = win, win.db
        w, lay = page()
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)
        self.layout().addWidget(w)
        lay.addWidget(header("Dashboard", "RRBP Advisors · www.rrbp.in — start a document, or pick up where you left off."))

        stats = QHBoxLayout()
        self.stat_labels = {}
        for key, text in (("generated", "Documents generated"), ("month", "This month"),
                          ("templates", "Approved templates"), ("drafts", "Draft templates"),
                          ("entities", "Clients in master")):
            c, cl = card()
            n = label("0", "statNum")
            cl.addWidget(n)
            cl.addWidget(label(text, "statLbl"))
            self.stat_labels[key] = n
            stats.addWidget(c)
        lay.addLayout(stats)

        actions, al = card(QHBoxLayout)
        al.addWidget(label("Quick actions", "h2"))
        al.addStretch()
        al.addWidget(button("New document  (Ctrl+N)", lambda: win.go("generate"), "primary"))
        al.addWidget(button("Turn a sample into a template", lambda: win.go("studio")))
        al.addWidget(button("Add a client", lambda: win.go("entities", new=True)))
        al.addWidget(button("Board meeting pack", lambda: win.go("generate", pack="Board Meeting Pack")))
        lay.addWidget(actions)

        grid = QGridLayout()
        grid.setSpacing(12)
        c1, l1 = card()
        l1.addWidget(label("Recent documents", "h2"))
        self.recent = table(["Document", "Client", "Created", "Format"], 0)
        self.recent.doubleClicked.connect(self.open_recent)
        l1.addWidget(self.recent)
        grid.addWidget(c1, 0, 0, 2, 1)

        c2, l2 = card()
        l2.addWidget(label("Upcoming meetings", "h2"))
        self.meet = table(["Date", "Client", "Meeting"], 1)
        self.meet.doubleClicked.connect(self.open_meeting)
        l2.addWidget(self.meet)
        grid.addWidget(c2, 0, 1)

        c3, l3 = card()
        l3.addWidget(label("Templates flagged for review", "h2"))
        l3.addWidget(label("Starter templates and any template hit by a law change. Open in the Library to "
                           "review and clear the flag.", "muted", True))
        self.review = table(["Template", "Law reference"], 0)
        self.review.doubleClicked.connect(lambda: win.go("library", select=selected_id(self.review)))
        l3.addWidget(self.review)
        grid.addWidget(c3, 1, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        lay.addLayout(grid, 1)

    def refresh(self):
        s = self.db.stats()
        for k, lb in self.stat_labels.items():
            lb.setText(str(s.get(k, 0)))
        rows = self.db.history(limit=15)
        fill_table(self.recent, [[r["title"], r["entity_name"] or "", r["created_at"][:16],
                                  " + ".join(x for x, p in (("DOCX", r["docx_path"]), ("PDF", r["pdf_path"])) if p)]
                                 for r in rows], [r["id"] for r in rows])
        ms = self.db.upcoming_meetings()
        fill_table(self.meet, [[F.short_date(m["date"]), m["entity_name"], f"{m['number'] or ''} {m['type']}"]
                               for m in ms], [(m["entity_id"], m["id"]) for m in ms])
        rv = self.db.q("SELECT id, title, law_ref FROM templates WHERE law_review=1 ORDER BY title")
        fill_table(self.review, [[r["title"], r["law_ref"] or ""] for r in rv], [r["id"] for r in rv])

    def open_recent(self):
        gid = selected_id(self.recent)
        r = self.db.one("SELECT * FROM generated WHERE id=?", (gid,))
        if r:
            open_path(r["pdf_path"] or r["docx_path"])

    def open_meeting(self):
        v = selected_id(self.meet)
        if v:
            self.win.go("generate", entity_id=v[0], meeting_id=v[1])

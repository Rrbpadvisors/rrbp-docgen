"""Main window: RRBP-branded sidebar navigation over the seven work screens."""
from __future__ import annotations

from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QListWidget, QListWidgetItem,
                               QStackedWidget, QLabel, QStatusBar)

from .. import APP_NAME, APP_VERSION, FIRM_NAME, FIRM_WEBSITE, paths
from .widgets import logo_pixmap, label


class MainWindow(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.setWindowTitle(f"{APP_NAME} — {FIRM_NAME}")
        self.resize(1360, 860)
        self.setMinimumSize(1100, 680)
        lp = paths.logo_path()
        if lp:
            self.setWindowIcon(QIcon(str(lp)))
        elif (paths.ASSETS_DIR / "app.ico").exists():
            self.setWindowIcon(QIcon(str(paths.ASSETS_DIR / "app.ico")))

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        # ---------------- sidebar
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 18, 0, 14)
        brand = QWidget()
        bv = QVBoxLayout(brand)
        bv.setContentsMargins(18, 0, 18, 10)
        self.logo = QLabel()
        self.logo.setPixmap(logo_pixmap(48, on_dark=True))
        bv.addWidget(self.logo)
        bv.addSpacing(6)
        bv.addWidget(label(APP_NAME, "brandName"))
        bv.addWidget(label("Compliance document generator", "brandSub"))
        sv.addWidget(brand)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        sv.addWidget(self.nav, 1)
        sv.addWidget(label(f"  {FIRM_NAME}\n  {FIRM_WEBSITE}\n  v{APP_VERSION}", "sideFoot"))
        h.addWidget(side)

        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        from .dashboard import DashboardPage
        from .library import LibraryPage
        from .studio import StudioPage
        from .entities import EntitiesPage
        from .generate import GeneratePage
        from .history import HistoryPage
        from .settings import SettingsPage

        self.pages = {}
        for key, title, cls in [
            ("dashboard", "Dashboard", DashboardPage),
            ("generate", "Generate", GeneratePage),
            ("library", "Template Library", LibraryPage),
            ("studio", "Template Studio", StudioPage),
            ("entities", "Entity Master", EntitiesPage),
            ("history", "History & Audit", HistoryPage),
            ("settings", "Settings", SettingsPage),
        ]:
            pg = cls(self)
            self.pages[key] = pg
            self.stack.addWidget(pg)
            it = QListWidgetItem(title)
            it.setData(Qt.UserRole, key)
            self.nav.addItem(it)
        self.nav.currentRowChanged.connect(self._on_nav)
        self.nav.setCurrentRow(0)

        sb = QStatusBar()
        sb.showMessage(f"{FIRM_NAME}  |  {FIRM_WEBSITE}  |  Data folder: {paths.data_dir()}")
        self.setStatusBar(sb)

        for seq, key in (("Ctrl+N", "generate"), ("Ctrl+K", "library"), ("Ctrl+E", "entities"),
                         ("Ctrl+H", "history")):
            QShortcut(QKeySequence(seq), self, activated=lambda k=key: self.go(k))
        QTimer.singleShot(1500, self.auto_backup)

    def _on_nav(self, row):
        key = self.nav.item(row).data(Qt.UserRole)
        self.stack.setCurrentWidget(self.pages[key])
        if hasattr(self.pages[key], "refresh"):
            self.pages[key].refresh()

    def go(self, key, **kwargs):
        for i in range(self.nav.count()):
            if self.nav.item(i).data(Qt.UserRole) == key:
                self.nav.setCurrentRow(i)
                break
        pg = self.pages[key]
        if kwargs and hasattr(pg, "load"):
            pg.load(**kwargs)

    def notify(self, text, ms=6000):
        self.statusBar().showMessage(text, ms)

    def refresh_branding(self):
        self.logo.setPixmap(logo_pixmap(48, on_dark=True))

    def auto_backup(self):
        """Daily automatic backup if a backup folder is set."""
        folder = self.db.get_setting("backup_dir")
        if not folder or self.db.get_setting("auto_backup", "1") != "1":
            return
        last = self.db.get_setting("last_backup")
        try:
            if last and datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S") < timedelta(hours=23):
                return
            out = self.db.backup(folder)
            self.notify(f"Automatic backup saved: {out.name}")
        except Exception as e:
            self.notify(f"Automatic backup failed: {e}", 10000)

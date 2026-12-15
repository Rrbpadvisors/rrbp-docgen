"""Shared UI helpers."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, QThread, Signal, QDate
from PySide6.QtGui import QDesktopServices, QPixmap, QPainter, QColor, QFont
from PySide6.QtWidgets import (QFrame, QLabel, QVBoxLayout, QHBoxLayout, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QWidget,
                               QLineEdit, QToolButton, QDialog, QCalendarWidget, QDialogButtonBox)

from .. import paths
from . import theme


def label(text, obj=None, wrap=False):
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    return lb


def button(text, slot=None, kind=None, tip=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def card(layout_cls=QVBoxLayout):
    f = QFrame()
    f.setObjectName("card")
    lay = layout_cls(f)
    lay.setContentsMargins(16, 14, 16, 14)
    return f, lay


def page():
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(24, 20, 24, 16)
    lay.setSpacing(12)
    return w, lay


def header(title, subtitle=""):
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(2)
    lay.addWidget(label(title, "h1"))
    if subtitle:
        lay.addWidget(label(subtitle, "muted", True))
    return w


def table(headers, stretch_col=None, select_rows=True):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    if select_rows:
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setAlternatingRowColors(False)
    t.setShowGrid(False)
    h = t.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch_col is not None:
        h.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.verticalHeader().setDefaultSectionSize(30)
    return t


def fill_table(t: QTableWidget, rows: list[list], ids: list | None = None):
    t.setRowCount(0)
    for r, row in enumerate(rows):
        t.insertRow(r)
        for c, val in enumerate(row):
            it = QTableWidgetItem("" if val is None else str(val))
            if c == 0 and ids is not None:
                it.setData(Qt.UserRole, ids[r])
            t.setItem(r, c, it)


def selected_id(t: QTableWidget):
    r = t.currentRow()
    if r < 0 or not t.item(r, 0):
        return None
    return t.item(r, 0).data(Qt.UserRole)


def info(parent, text, title="RRBP DocGen"):
    QMessageBox.information(parent, title, text)


def warn(parent, text, title="RRBP DocGen"):
    QMessageBox.warning(parent, title, text)


def ask(parent, text, title="RRBP DocGen") -> bool:
    return QMessageBox.question(parent, title, text) == QMessageBox.Yes


def open_path(path):
    if not path:
        return
    p = Path(path)
    if not p.exists():
        return
    if os.name == "nt":
        os.startfile(str(p))  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def open_folder(path):
    if not path:
        return
    p = Path(path)
    open_path(p if p.is_dir() else p.parent)


def logo_pixmap(height=44, on_dark=True) -> QPixmap:
    lp = paths.logo_path()
    if lp:
        pm = QPixmap(str(lp))
        if not pm.isNull():
            return pm.scaledToHeight(height, Qt.SmoothTransformation)
    # text mark fallback
    w = int(height * 2.1)
    pm = QPixmap(w, height)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("white" if on_dark else theme.NAVY))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, w, height, 8, 8)
    f = QFont("Segoe UI", int(height * 0.38))
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(theme.NAVY if on_dark else "white"))
    p.drawText(pm.rect(), Qt.AlignCenter, "RRBP")
    p.setPen(QColor(theme.GREEN))
    p.drawLine(int(w * 0.2), int(height * 0.82), int(w * 0.8), int(height * 0.82))
    p.end()
    return pm


class Worker(QThread):
    """Run a function off the UI thread."""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw

    def run(self):
        try:
            self.done.emit(self.fn(*self.args, **self.kw))
        except Exception as e:  # pragma: no cover - surfaced to user
            import traceback
            traceback.print_exc()
            self.failed.emit(str(e))


class DateLine(QWidget):
    """Line edit that accepts any date text, with a calendar picker button."""
    def __init__(self, text=""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.edit = QLineEdit(text)
        self.edit.setPlaceholderText("YYYY-MM-DD or 12/10/2026")
        btn = QToolButton()
        btn.setText("📅")
        btn.clicked.connect(self.pick)
        lay.addWidget(self.edit)
        lay.addWidget(btn)

    def pick(self):
        from ..formatters import parse_date
        dlg = QDialog(self)
        dlg.setWindowTitle("Pick a date")
        v = QVBoxLayout(dlg)
        cal = QCalendarWidget()
        d = parse_date(self.edit.text())
        if d:
            cal.setSelectedDate(QDate(d.year, d.month, d.day))
        v.addWidget(cal)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        cal.activated.connect(lambda _: dlg.accept())
        v.addWidget(bb)
        if dlg.exec():
            self.edit.setText(cal.selectedDate().toString("yyyy-MM-dd"))

    def text(self):
        return self.edit.text()

    def setText(self, t):
        self.edit.setText(t)

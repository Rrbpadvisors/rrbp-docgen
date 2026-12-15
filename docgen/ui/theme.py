"""RRBP colours and the application stylesheet."""

NAVY = "#2F328A"
NAVY_DARK = "#23246A"
GREEN = "#5C9E30"
INK = "#1F2333"
MUTED = "#6B7080"
LINE = "#DADDE6"
BG = "#F4F5F9"
CARD = "#FFFFFF"
AMBER = "#C98A12"
RED = "#B3261E"

QSS = f"""
* {{ font-family: "Segoe UI", "Noto Sans", Arial; font-size: 10pt; color: {INK}; }}
QMainWindow, QWidget#page {{ background: {BG}; }}
QWidget#sidebar {{ background: {NAVY}; }}
QListWidget#nav {{ background: transparent; border: none; outline: 0; padding-top: 6px; }}
QListWidget#nav::item {{ color: #E6E8F5; padding: 11px 18px; border-left: 4px solid transparent; }}
QListWidget#nav::item:hover {{ background: {NAVY_DARK}; }}
QListWidget#nav::item:selected {{ background: {NAVY_DARK}; color: white; border-left: 4px solid {GREEN};
    font-weight: 600; }}
QLabel#brandName {{ color: white; font-size: 15pt; font-weight: 700; }}
QLabel#brandSub {{ color: #C9CCEA; font-size: 8.5pt; }}
QLabel#sideFoot {{ color: #C9CCEA; font-size: 8.5pt; }}
QLabel#h1 {{ font-size: 17pt; font-weight: 700; color: {NAVY}; }}
QLabel#h2 {{ font-size: 11.5pt; font-weight: 600; color: {INK}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#statNum {{ font-size: 22pt; font-weight: 700; color: {NAVY}; }}
QLabel#statLbl {{ color: {MUTED}; }}
QFrame#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 8px; }}
QGroupBox {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 8px; margin-top: 14px;
    padding: 14px 10px 10px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {NAVY}; }}
QPushButton {{ background: white; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {NAVY}; }}
QPushButton:disabled {{ color: #A0A4B0; }}
QPushButton#primary {{ background: {NAVY}; color: white; border: 1px solid {NAVY}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {NAVY_DARK}; }}
QPushButton#success {{ background: {GREEN}; color: white; border: 1px solid {GREEN}; font-weight: 600; }}
QPushButton#danger {{ color: {RED}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {{
    background: white; border: 1px solid {LINE}; border-radius: 5px; padding: 4px 6px;
    selection-background-color: {NAVY}; selection-color: white; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus {{ border: 1px solid {NAVY}; }}
QLineEdit[master="true"] {{ background: #F1F6EC; }}
QLineEdit[missing="true"], QPlainTextEdit[missing="true"] {{ border: 1px solid {RED}; }}
QTableWidget, QTreeWidget, QListWidget {{ background: white; border: 1px solid {LINE}; border-radius: 6px;
    gridline-color: #EEF0F4; selection-background-color: #DCE0F5; selection-color: {INK}; }}
QHeaderView::section {{ background: #EEF0F6; border: none; border-bottom: 1px solid {LINE};
    padding: 6px; font-weight: 600; color: {INK}; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 6px; background: white; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 8px 16px; border: none; color: {MUTED}; }}
QTabBar::tab:selected {{ color: {NAVY}; border-bottom: 3px solid {NAVY}; font-weight: 600; }}
QStatusBar {{ background: white; border-top: 1px solid {LINE}; color: {MUTED}; }}
QScrollArea {{ border: none; background: transparent; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 4px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QSplitter::handle {{ background: {BG}; }}
"""

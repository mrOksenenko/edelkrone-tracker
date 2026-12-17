"""shadcn/ui look (dark, zinc palette) for Qt: stylesheet and the few widgets Qt does not have."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

BG = "#09090b"
CARD = "#0c0c0e"
BORDER = "#27272a"
MUTED = "#18181b"
ACCENT = "#27272a"
FG = "#fafafa"
MUTED_FG = "#a1a1aa"
RED = "#dc2626"
RED_HOVER = "#b91c1c"
GREEN = "#22c55e"
AMBER = "#f59e0b"
BLUE = "#38bdf8"


def _icons() -> dict:
    """Small images the stylesheet needs, drawn on the fly."""
    folder = Path(tempfile.mkdtemp(prefix="edelkrone-ui-"))

    def draw(name, colour, points):
        img = QImage(32, 32, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(colour), 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(*xy) for xy in points])
        p.end()
        path = folder / name
        img.save(str(path))
        return path.as_posix()

    return {"chevron": draw("chevron.png", MUTED_FG, [(8, 12), (16, 20), (24, 12)]),
            "check": draw("check.png", BG, [(7, 17), (13, 23), (25, 10)])}


def stylesheet() -> str:
    icons = _icons()
    return f"""
    QWidget {{ color: {FG}; font-size: 13px; }}
    QMainWindow, QDialog, QMessageBox {{ background: {BG}; }}
    QToolTip {{ background: {BG}; color: {FG}; border: 1px solid {BORDER}; padding: 6px 8px; }}
    QStatusBar {{ background: {BG}; color: {MUTED_FG}; }}
    QLabel {{ background: transparent; }}
    QLabel[role="title"] {{ font-size: 14px; font-weight: 600; }}
    QLabel[role="muted"] {{ color: {MUTED_FG}; font-size: 12px; }}
    QLabel[role="badge"] {{ border: 1px solid {BORDER}; border-radius: 11px; padding: 3px 10px;
                            font-size: 12px; font-weight: 500; }}

    QFrame[role="card"] {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}
    QFrame[role="segment"] {{ background: {MUTED}; border: none; border-radius: 10px; }}

    QPushButton {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px;
                   padding: 8px 14px; font-weight: 500; }}
    QPushButton:hover {{ background: {ACCENT}; }}
    QPushButton:pressed {{ background: #3f3f46; }}
    QPushButton:disabled {{ color: #52525b; border-color: {MUTED}; }}
    QPushButton[variant="primary"] {{ background: {FG}; color: {MUTED}; border-color: {FG}; }}
    QPushButton[variant="primary"]:hover {{ background: #e4e4e7; }}
    QPushButton[variant="primary"]:disabled {{ background: #52525b; border-color: #52525b; }}
    QPushButton[variant="destructive"] {{ background: {RED}; color: {FG}; border-color: {RED}; font-weight: 600; }}
    QPushButton[variant="destructive"]:hover {{ background: {RED_HOVER}; }}
    QPushButton[variant="active"] {{ background: {GREEN}; color: #052e16; border-color: {GREEN}; font-weight: 700; }}
    QPushButton[variant="active"]:hover {{ background: #4ade80; }}
    QPushButton[variant="segment"] {{ background: transparent; color: {MUTED_FG}; border: 1px solid transparent;
                                      border-radius: 7px; padding: 6px 3px; }}
    QPushButton[variant="segment"]:hover {{ color: {FG}; }}
    QPushButton[variant="segment"]:checked {{ background: {BG}; color: {FG}; border-color: {BORDER}; }}

    QComboBox, QDoubleSpinBox, QLineEdit {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px;
                                 padding: 7px 12px; selection-background-color: {ACCENT}; }}
    QComboBox:hover {{ background: {MUTED}; }}
    QComboBox::drop-down {{ border: none; width: 30px; }}
    QComboBox::down-arrow {{ image: url("{icons['chevron']}"); width: 13px; height: 13px; }}
    QComboBox QAbstractItemView {{ background: {BG}; border: 1px solid {BORDER}; padding: 4px;
                                   selection-background-color: {ACCENT}; selection-color: {FG}; outline: 0; }}

    QListWidget {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; outline: 0; }}
    QListWidget::item {{ padding: 8px 6px; border-radius: 6px; }}
    QListWidget::item:hover, QListWidget::item:selected {{ background: {MUTED}; color: {FG}; }}
    QListWidget::indicator {{ width: 14px; height: 14px; border: 1px solid #52525b; border-radius: 4px; }}
    QListWidget::indicator:checked {{ background: {FG}; border-color: {FG}; image: url("{icons['check']}"); }}

    QSlider {{ background: transparent; min-height: 20px; }}
    QSlider::groove:horizontal {{ height: 6px; background: {ACCENT}; border-radius: 3px; }}
    QSlider::sub-page:horizontal {{ background: {FG}; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {BG}; border: 2px solid {FG}; width: 12px; height: 12px;
                                  margin: -5px 0; border-radius: 8px; }}
    QSlider::sub-page:horizontal:disabled {{ background: #52525b; }}
    QSlider::handle:horizontal:disabled {{ border-color: #52525b; }}

    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {ACCENT}; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
        height: 0; background: none; }}
    """


def apply(app):
    app.setStyle("Fusion")
    palette = QPalette()
    for role, colour in ((QPalette.Window, BG), (QPalette.WindowText, FG), (QPalette.Base, BG),
                         (QPalette.AlternateBase, MUTED), (QPalette.Text, FG), (QPalette.Button, BG),
                         (QPalette.ButtonText, FG), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, FG),
                         (QPalette.PlaceholderText, MUTED_FG), (QPalette.ToolTipBase, BG),
                         (QPalette.ToolTipText, FG)):
        palette.setColor(role, QColor(colour))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet())


def label(text="", role=None, wrap=False) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text, variant=None, on_click=None) -> QPushButton:
    b = QPushButton(text)
    if variant:
        b.setProperty("variant", variant)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)            # keys belong to the window shortcuts
    if on_click:
        b.clicked.connect(lambda _=False: on_click())
    return b


class Card(QFrame):
    """A bordered block with a title and an optional muted description."""

    def __init__(self, title, description=""):
        super().__init__()
        self.setProperty("role", "card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 16)
        self.body.setSpacing(10)
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label(title, "title"))
        if description:
            head.addWidget(label(description, "muted", wrap=True))
        self.body.addLayout(head)

    def add(self, widget):
        self.body.addWidget(widget)
        return widget

    def row(self, *widgets):
        line = QHBoxLayout()
        line.setSpacing(8)
        for w in widgets:
            line.addWidget(w)
        self.body.addLayout(line)


class Segmented(QFrame):
    """shadcn tabs list / toggle group."""
    chosen = Signal(int)

    def __init__(self, titles):
        super().__init__()
        self.setProperty("role", "segment")
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(False)
        self.buttons = []
        for i, title in enumerate(titles):
            b = button(title, "segment", lambda i=i: self._clicked(i))
            b.setCheckable(True)
            row.addWidget(b, 1)
            self.buttons.append(b)

    def _clicked(self, index):
        self.select(index)
        self.chosen.emit(index)

    def select(self, index):
        """Highlight one button, or none with -1."""
        for i, b in enumerate(self.buttons):
            b.setChecked(i == index)


class Switch(QAbstractButton):
    def __init__(self, on=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def sizeHint(self):
        return QSize(38, 22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(FG if self.isChecked() else "#3f3f46"))
        p.drawRoundedRect(QRectF(0, 1, 36, 20), 10, 10)
        p.setBrush(QColor(BG if self.isChecked() else FG))
        p.drawEllipse(QRectF(18 if self.isChecked() else 2, 3, 16, 16))


class SwitchRow(QWidget):
    toggled = Signal(bool)

    def __init__(self, text, on):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(label(text, wrap=True), 1)
        self.switch = Switch(on)
        self.switch.toggled.connect(self.toggled)
        row.addWidget(self.switch)


class Stick(QWidget):
    """A one-axis joystick: drag the knob, it springs back when let go.

    While held it keeps reporting its value, so that a lost mouse release cannot leave a motor running.
    """
    moved = Signal(float)

    def __init__(self, vertical=False):
        super().__init__()
        self.vertical, self.value, self.held = vertical, 0.0, False
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        if vertical:
            self.setFixedSize(44, 104)
        else:
            self.setMinimumSize(200, 44)
        self.beat = QTimer(self)
        self.beat.setInterval(100)
        self.beat.timeout.connect(self._beat)

    def _beat(self):
        if not self.window().isActiveWindow():
            self.release()
        elif self.held:
            self.moved.emit(self.value)

    def release(self):
        if not self.held:
            return
        self.held, self.value = False, 0.0
        self.beat.stop()
        self.moved.emit(0.0)
        self.update()

    def _set(self, position):
        travel = (self.height() if self.vertical else self.width()) / 2 - 16
        offset = (self.height() / 2 - position.y()) if self.vertical else (position.x() - self.width() / 2)
        push = max(-1.0, min(1.0, offset / travel))
        self.value = 0.0 if abs(push) < 0.08 else push * abs(push) * 0.7 + push * 0.3   # fine near the middle
        self.moved.emit(self.value)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.held = True
            self.beat.start()
            self._set(event.position())

    def mouseMoveEvent(self, event):
        if self.held:
            self._set(event.position())

    def mouseReleaseEvent(self, _):
        self.release()

    def hideEvent(self, _):
        self.release()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.35)
        w, h = self.width(), self.height()
        track = QRectF(w / 2 - 16, 0, 32, h) if self.vertical else QRectF(0, h / 2 - 16, w, 32)
        p.setPen(QPen(QColor(BORDER), 1))
        p.setBrush(QColor(MUTED))
        p.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        p.setPen(QColor(MUTED_FG))
        ends = ((QRectF(track.x(), 4, 32, 20), "▲"), (QRectF(track.x(), h - 24, 32, 20), "▼")) if self.vertical \
            else ((QRectF(6, track.y(), 24, 32), "◀"), (QRectF(w - 30, track.y(), 24, 32), "▶"))
        for rect, arrow in ends:
            p.drawText(rect, Qt.AlignCenter, arrow)
        travel = (h if self.vertical else w) / 2 - 16
        push = max(-1.0, min(1.0, self.value))
        centre = QPointF(w / 2, h / 2 - push * travel) if self.vertical else QPointF(w / 2 + push * travel, h / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(FG))
        p.drawEllipse(centre, 13, 13)

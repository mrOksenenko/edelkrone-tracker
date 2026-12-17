"""shadcn/ui look (dark, zinc palette) for Qt: stylesheet and the few widgets Qt does not have."""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractScrollArea, QAbstractSpinBox, QApplication, QButtonGroup, QComboBox, QFrame,
    QHBoxLayout, QLabel, QPushButton, QSlider, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget,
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


class WheelGuard(QObject):
    """Scrolling over a slider, a list or a number must scroll the page, not change the value.

    The wheel is handed to the scrolled page the control sits on; the control never sees it.
    """
    CONTROLS = (QSlider, QComboBox, QAbstractSpinBox)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and isinstance(obj, self.CONTROLS):
            parent = obj.parent()
            while parent is not None and not isinstance(parent, QAbstractScrollArea):
                parent = parent.parent()
            if parent is not None:
                QApplication.sendEvent(parent.viewport(), event)
            else:
                event.ignore()
            return True
        return False


class Slider(QSlider):
    """A horizontal slider that goes where it is pressed and then follows the pointer.

    Qt's own slider moves a page step toward a press on the groove; this one puts the handle under the pointer.
    The wheel does nothing to it (see WheelGuard).
    """

    def _value_at(self, x):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
        groove = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderGroove, self)
        span = max(1, groove.width() - handle.width())
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), round(x - groove.x() - handle.width() / 2),
                                              span)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.orientation() == Qt.Horizontal:
            self.setValue(self._value_at(event.position().x()))
            self.setSliderDown(True)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.isSliderDown():
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        event.ignore()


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
    app._wheel_guard = WheelGuard(app)              # kept alive by the application
    app.installEventFilter(app._wheel_guard)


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


class Dial(QWidget):
    """A wheel for a value between `low` and `high`: press it and turn it with the pointer.

    The wheel turns by the angle the pointer goes round the centre, so a slow small movement is a
    small change and the pointer may be anywhere on the wheel. `per_turn` is how much a full turn
    changes the value; Shift makes it five times finer. The mouse wheel does not turn it.
    While held it keeps reporting its value (`held` is True), so the owner can repeat the order.
    """
    changed = Signal(float)
    released = Signal()

    def __init__(self, low=0.0, high=100.0, per_turn=20.0):
        super().__init__()
        self.low, self.high, self.per_turn = low, high, per_turn
        self.value, self.held, self._last = (low + high) / 2, False, 0.0
        self.setFixedSize(190, 190)
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def set_range(self, low, high):
        self.low, self.high = low, max(high, low)
        self.value = max(self.low, min(self.high, self.value))
        self.update()

    def set_value(self, value):
        """The value from outside (the ring's real position); ignored while the wheel is being turned."""
        if not self.held and value is not None:
            self.value = max(self.low, min(self.high, float(value)))
            self.update()

    def _angle(self, position):
        return math.atan2(position.y() - self.height() / 2, position.x() - self.width() / 2)

    def _turn(self, delta):
        value = max(self.low, min(self.high, self.value + delta))
        if value != self.value:
            self.value = value
            self.changed.emit(value)
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.held, self._last = True, self._angle(event.position())
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if not self.held:
            return
        angle = self._angle(event.position())
        step = (angle - self._last + math.pi) % (2 * math.pi) - math.pi         # the way round, whichever side
        self._last = angle
        fine = 0.2 if event.modifiers() & Qt.ShiftModifier else 1.0
        self._turn(math.degrees(step) / 360.0 * self.per_turn * fine)

    def mouseReleaseEvent(self, _):
        self.release()

    def release(self):
        if self.held:
            self.held = False
            self.setCursor(Qt.OpenHandCursor)
            self.released.emit()
            self.update()

    def hideEvent(self, _):
        self.release()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.35)
        w, h = self.width(), self.height()
        centre = QPointF(w / 2, h / 2)
        radius = min(w, h) / 2 - 6
        p.setPen(QPen(QColor(BORDER), 2))
        p.setBrush(QColor(MUTED))
        p.drawEllipse(centre, radius, radius)
        turned = self.value / self.per_turn * 2 * math.pi
        p.setPen(QPen(QColor(MUTED_FG), 2, Qt.SolidLine, Qt.RoundCap))
        for i in range(48):                                      # the grip: ridges that go round with the wheel
            a = turned + i * 2 * math.pi / 48
            long = 14 if i % 4 == 0 else 8
            inner, outer = radius - 4 - long, radius - 4
            p.drawLine(QPointF(centre.x() + inner * math.sin(a), centre.y() - inner * math.cos(a)),
                       QPointF(centre.x() + outer * math.sin(a), centre.y() - outer * math.cos(a)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(FG))                                   # the index at the top, which does not turn
        p.drawPolygon([QPointF(w / 2 - 6, 1), QPointF(w / 2 + 6, 1), QPointF(w / 2, 11)])
        p.setPen(QColor(FG))
        p.drawText(QRectF(0, h / 2 - 14, w, 28), Qt.AlignCenter, f"{self.value:.1f} %")


class RingMap(QWidget):
    """The ring of the lens as a bar from 0 to 100 %: where macro and infinity are, the points where the
    subject was sharp, and where the ring is now. It shows at once what a press of a button has changed."""

    dragged = Signal(float)          # the marker was pulled to this percent

    def __init__(self):
        super().__init__()
        self.macro = self.inf = self.now = None
        self.points = []
        self.goal = None             # where the marker was pulled to, until the ring is there
        self.low, self.high = 0.0, 100.0
        self.setMinimumHeight(64)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Press or drag on the bar: the ring runs to that place at the speed set under "
                        "\"Focus follows the person\".")

    def set_limits(self, low, high):
        self.low, self.high = low, high

    def _percent(self, x):
        value = (x - 16) / max(1.0, self.width() - 32) * 100.0
        return max(self.low, min(self.high, value))

    def _pull(self, event):
        if self.isEnabled():
            self.goal = self._percent(event.position().x())
            self.dragged.emit(self.goal)
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pull(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._pull(event)

    def set_data(self, macro, inf, points, now):
        self.macro, self.inf, self.points, self.now = macro, inf, list(points), now
        if self.goal is not None and now is not None and abs(self.goal - now) < 0.5:
            self.goal = None
        self.update()

    def _x(self, percent):
        return 16 + (self.width() - 32) * max(0.0, min(100.0, percent)) / 100.0

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = 30
        track = QRectF(16, y - 4, self.width() - 32, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(track, 4, 4)
        if self.macro is not None and self.inf is not None:                  # the part the lens can be focused in
            left, right = sorted((self._x(self.macro), self._x(self.inf)))
            p.setBrush(QColor("#52525b"))
            p.drawRoundedRect(QRectF(left, y - 4, right - left, 8), 4, 4)
        for percent in self.points:                                          # where the subject was sharp
            p.setBrush(QColor(GREEN))
            p.drawEllipse(QPointF(self._x(percent), y), 4.5, 4.5)
        for percent, text, colour in ((self.macro, "macro", AMBER), (self.inf, "∞ infinity", BLUE)):
            if percent is None:
                continue
            x = self._x(percent)
            p.setPen(QPen(QColor(colour), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y - 12), QPointF(x, y + 12))
            p.setPen(QColor(colour))
            width = 70
            left = min(max(0.0, x - width / 2), self.width() - width)
            p.drawText(QRectF(left, y + 14, width, 16), Qt.AlignCenter, text)
        if self.now is not None:                                             # the ring now
            x = self._x(self.now)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(FG))
            p.drawPolygon([QPointF(x - 6, 2), QPointF(x + 6, 2), QPointF(x, 14)])
        if self.goal is not None:                                            # where the ring is going
            x = self._x(self.goal)
            p.setPen(QPen(QColor(FG), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon([QPointF(x - 6, 2), QPointF(x + 6, 2), QPointF(x, 14)])

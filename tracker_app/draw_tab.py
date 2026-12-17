"""The Draw tab: type a word, see it, learn what exposure to set, let the laser write it."""
from __future__ import annotations

from PySide6.QtCore import QLocale, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

import theme
from engine import draw


class Canvas(QWidget):
    """The planned strokes, and over them the way the head has really gone."""

    def __init__(self):
        super().__init__()
        self.strokes, self.trail, self.dot = [], [], None
        self.setMinimumHeight(150)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        if not self.strokes:
            return
        xs = [x for s in self.strokes for x, _ in s]
        ys = [y for s in self.strokes for _, y in s]
        k = min((self.width() - 32) / max(max(xs) - min(xs), 1.0),
                (self.height() - 32) / max(max(ys) - min(ys), 1.0))
        mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

        def at(point):
            return QPointF(self.width() / 2 + (point[0] - mx) * k, self.height() / 2 - (point[1] - my) * k)

        for lines, colour, width in ((self.strokes, "#52525b", 2), (self.trail, theme.RED, 3)):
            p.setPen(QPen(QColor(colour), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for line in lines:
                if len(line) == 1:
                    p.drawPoint(at(line[0]))
                else:
                    p.drawPolyline(QPolygonF([at(v) for v in line]))
        if self.dot:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.FG))
            p.drawEllipse(at(self.dot), 4, 4)


class DrawTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.s, self.rig = window, window.s, window.rig
        self.strokes = []
        self.axes, self.has_laser = [], False
        self.running = ""            # what is being drawn now
        self.phase = ""
        self.closed = True           # the "close the shutter" cue has been given

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 4, 0)
        box.setSpacing(12)

        what = theme.Card("Write with the laser", "Point the laser at the middle of where the writing should "
                                                  "be, with the head level and square to the wall.")
        self.text = what.add(QLineEdit(self.s.draw_text))
        self.text.setMaxLength(12)
        self.text.setPlaceholderText("A letter or a word")
        self.text.textChanged.connect(self.changed)
        self.text.returnPressed.connect(self.text.clearFocus)
        sizes = QHBoxLayout()
        self.height_box = self._number("Letter height, cm", "draw_height_cm", 2, 300, 0, sizes)
        self.distance_box = self._number("Distance to wall, m", "draw_distance_m", 0.3, 30, 1, sizes)
        what.body.addLayout(sizes)
        speed = what.add(window.slider("Drawing speed", "draw_speed", 0.04, 0.3, 0.01))
        speed.setToolTip("Slower draws cleaner and brighter lines, and needs a longer exposure.")
        window.sliders["draw_speed"][0].valueChanged.connect(self.changed)
        self.speed_slider = speed
        self.canvas = what.add(Canvas())
        self.size_label = what.add(theme.label(role="muted", wrap=True))
        box.addWidget(what)

        shot = theme.Card("Camera", "On a tripod, not on the head. Manual mode and manual focus, ISO 100, "
                                    "f/8, a dim room.")
        self.exposure = shot.add(theme.label("", "title", wrap=True))
        self.detail = shot.add(theme.label("", "muted", wrap=True))
        box.addWidget(shot)

        go = theme.Card("Run")
        self.aim_button = go.add(theme.button("Aim: laser on for 10 seconds", on_click=window.laser))
        self.rehearse_button = theme.button("Rehearse (laser off)", on_click=lambda: self.start(False))
        self.draw_button = theme.button("Draw with laser", "primary", lambda: self.start(True))
        go.row(self.rehearse_button, self.draw_button)
        self.status = go.add(theme.label("Rehearse first: it measures the real drawing time.", "muted",
                                         wrap=True))
        box.addWidget(go)
        box.addStretch(1)
        self.changed()

    def _number(self, title, key, low, high, decimals, row):
        column = QVBoxLayout()
        column.addWidget(theme.label(title, "muted"))
        number = QDoubleSpinBox()
        number.setLocale(QLocale(QLocale.English))
        number.setDecimals(decimals)
        number.setRange(low, high)
        number.setButtonSymbols(QDoubleSpinBox.NoButtons)
        number.setValue(getattr(self.s, key))
        number.valueChanged.connect(lambda value: (setattr(self.s, key, value), self.changed()))
        column.addWidget(number)
        row.addLayout(column)
        return number

    def key(self):
        return f"{self.s.draw_text}|{self.s.draw_height_cm:g}|{self.s.draw_distance_m:g}|{self.s.draw_speed:g}"

    def seconds(self):
        """(shutter-open time, measured or only estimated)."""
        if self.s.draw_timed == self.key():
            return self.s.draw_seconds, True
        return draw.estimate(self.strokes, self.s.draw_speed, self.s.draw_rate), False

    def changed(self, *_):
        if not hasattr(self, "exposure"):
            return
        self.s.draw_text = self.text.text()
        try:
            self.strokes, (wide, high) = draw.plan(self.s.draw_text, self.s.draw_height_cm,
                                                   self.s.draw_distance_m)
        except ValueError as e:
            self.strokes = []
            self.size_label.setText(str(e))
            self.exposure.setText("Exposure: –")
            self.detail.setText("")
        else:
            self.size_label.setText(f"On the wall: {wide:.0f} × {high:.0f} cm")
            self.show_exposure()
        self.canvas.strokes, self.canvas.trail, self.canvas.dot = self.strokes, [], None
        self.canvas.update()
        self.enable()

    def show_exposure(self):
        seconds, measured = self.seconds()
        shutter, bulb = draw.shutter(seconds)
        self.exposure.setText(f"Exposure: Bulb, about {shutter} s" if bulb else f"Exposure: {shutter} s")
        source = "measured on the head" if measured else "estimate: a rehearsal measures it exactly"
        close = " Close the shutter when the app says so." if bulb else ""
        self.detail.setText(f"The writing takes {'' if measured else 'about '}{seconds:.0f} s from "
                            f"“open the shutter” ({source}).{close}")

    def set_device(self, info):
        self.axes = info["axes"] if info else []
        self.has_laser = bool(info and info["laser"])
        if info and not self.has_laser:
            self.status.setText("This device has no laser: only a rehearsal is possible. "
                                "The HeadPLUS has one.")
        self.enable()

    def enable(self):
        idle = not self.running
        ready = idle and bool(self.strokes) and {"pan", "tilt"} <= set(self.axes)
        self.rehearse_button.setEnabled(ready)
        self.draw_button.setEnabled(ready and self.has_laser)
        self.aim_button.setEnabled(idle and self.has_laser)
        for widget in (self.text, self.height_box, self.distance_box, self.speed_slider):
            widget.setEnabled(idle)

    def start(self, light):
        self.changed()
        if not self.strokes:
            return
        seconds, measured = self.seconds()
        shutter, bulb = draw.shutter(seconds)
        if light and not self.window_.confirm(
                f"The laser will write “{self.s.draw_text}” on the wall.\n\n"
                f"Is it pointed at a plain wall, away from people and mirrors?\n"
                f"Camera: {'Bulb' if bulb else f'{shutter} s'}. Do not press the shutter until the app says."
                + ("" if measured else "\n\nNot rehearsed yet: this exposure is only a guess.")):
            return
        self.window_.setFocus()                 # so that Space stops
        if not self.rig.draw(draw.Plot(self.strokes, self.s.draw_speed, light)):
            return
        self.running, self.phase, self.closed = self.key(), "", False
        self.canvas.trail, self.canvas.dot = [], None
        self.status.setText("Measuring how fast the head turns… Space stops.")
        self.enable()

    def on_progress(self, data):
        if not self.running:
            return
        phase = data["phase"]
        if phase == "draw":
            if self.phase != "draw":
                self.canvas.trail.append([])
            self.canvas.trail[-1].append(data["position"])
        self.canvas.dot = data["position"]
        self.canvas.update()
        if phase == "ready":
            if self.phase != "ready":
                QApplication.beep()
            self.status.setText(f"<b>OPEN THE SHUTTER NOW</b> — writing starts in {data['countdown']:.0f} s")
        elif data["seconds"] is not None:
            self._close_cue(data["seconds"])
        elif phase == "draw" or (phase == "move" and self.canvas.trail):
            self.status.setText(f"Writing… {data['progress']:.0%}. Space stops.")
        self.phase = phase

    def _close_cue(self, seconds):
        if not self.closed:
            self.closed = True
            QApplication.beep()
            self.status.setText(f"<b>Done — the shutter can close.</b> It took {seconds:.1f} s.")

    def on_done(self, data):
        key, self.running = self.running, ""
        if data["rate"]:
            self.s.draw_rate = data["rate"]
        if data["seconds"] is not None and key:
            self.s.draw_timed, self.s.draw_seconds = key, data["seconds"]
        self.canvas.dot = None
        self.canvas.update()
        if not data["ok"] and data["seconds"] is None:
            self.status.setText(data["error"] or "Stopped. The laser is off.")
        else:
            self._close_cue(data["seconds"])
            if not data["light"]:
                self.status.setText(f"Rehearsal done: {data['seconds']:.1f} s. Set the camera as shown above.")
        if self.strokes:
            self.show_exposure()
        self.enable()

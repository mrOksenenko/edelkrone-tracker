"""Keypoints on the Slider tab: record positions, then let the carriage travel through them."""
from __future__ import annotations

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

import logging

import theme
from engine import keys


class KeysCard(theme.Card):
    def __init__(self, window):
        super().__init__("Keypoints", "Record positions of the slider or the jib boom and let it travel "
                                      "through them. Head tracking keeps working during the run: the camera "
                                      "moves along the rail and follows the face.")
        self.w, self.s, self.rig = window, window.s, window.rig
        self.running = False
        self.here = None                 # last position the slider reported, cm

        self.list = self.add(QListWidget())
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setMinimumHeight(120)
        self.list.currentRowChanged.connect(self._selected)

        self.add_button = theme.button("Add current position", "primary", self.add_here)
        self.delete_button = theme.button("Delete", on_click=self.delete)
        self.row(self.add_button, self.delete_button)

        edit = QHBoxLayout()
        edit.setSpacing(8)
        edit.addWidget(theme.label("Selected point, cm", "muted"))
        self.value = QDoubleSpinBox()
        self.value.setLocale(QLocale(QLocale.English))
        self.value.setDecimals(1)
        self.value.setRange(-500.0, 500.0)
        self.value.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.value.valueChanged.connect(self._edited)
        edit.addWidget(self.value, 1)
        self.up_button = theme.button("▲", on_click=lambda: self.move(-1))
        self.down_button = theme.button("▼", on_click=lambda: self.move(1))
        self.go_button = theme.button("Go to it", on_click=self.go_to)
        for b in (self.up_button, self.down_button, self.go_button):
            edit.addWidget(b)
        self.body.addLayout(edit)

        self.add(theme.label("Order of travel is the order in the list. Positions are in cm on the rail, as the "
                             "slider reports them. After the module has been switched off record them again.",
                             "muted", wrap=True))

        self.mode = self.add(theme.Segmented([keys.MODE_TITLES[m] for m in keys.MODES]))
        self.mode.select(keys.MODES.index(self.s.key_mode if self.s.key_mode in keys.MODES else "once"))
        self.mode.chosen.connect(lambda i: setattr(self.s, "key_mode", keys.MODES[i]) or self._enable())
        self.add(window.slider("Speed", "key_speed", 0.05, 1.0, 0.05))
        self.ease = self.add(window.check("Slow down into every point", "key_ease"))
        self.add(window.slider("Slowing starts this far before a point, cm", "key_slow_cm", 2, 30, 1))
        self.add(window.slider("Wait at every point, s", "key_dwell", 0, 10, 0.5))
        for key in ("key_speed", "key_slow_cm", "key_dwell"):       # these may be changed during a run
            window.sliders[key][0].valueChanged.connect(lambda _: self._live())
        self.ease.toggled.connect(lambda _: self._live())
        self.add(theme.label("Without slowing the carriage keeps its speed up to every point and passes the "
                             "middle ones without stopping; it always stops at the ends and when the direction "
                             "turns round, abruptly at speed.", "muted", wrap=True))

        self.play_button = theme.button("▶  Play", "primary", self.play_or_stop)
        self.stop_button = theme.button("Stop  (Space)", "destructive", window.stop_all)
        self.row(self.play_button, self.stop_button)
        self.status = self.add(theme.label("", "muted", wrap=True))
        self._fill()

    # ---- the list ----------------------------------------------------------

    def _fill(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        for i, cm in enumerate(self.s.key_points, 1):
            self.list.addItem(QListWidgetItem(self._line(i, cm)))
        if self.s.key_points:
            self.list.setCurrentRow(min(select if select is not None else 0, len(self.s.key_points) - 1))
        self.list.blockSignals(False)
        self._selected(self.list.currentRow())

    def _outside(self, cm):
        window = self.rig.slide_window()
        return window is not None and not window[0] <= cm <= window[1]

    def _line(self, number, cm):
        return f"{number}      {cm:+.1f} cm" + ("      ⚠ outside the rail range" if self._outside(cm) else "")

    def refresh_list(self):
        if not self.running:
            self._fill(max(self.list.currentRow(), 0))

    def _selected(self, row):
        self.value.blockSignals(True)
        if 0 <= row < len(self.s.key_points):
            self.value.setValue(self.s.key_points[row])
        self.value.blockSignals(False)
        self._enable()

    def _edited(self, cm):
        row = self.list.currentRow()
        if 0 <= row < len(self.s.key_points) and not self.running:
            self.s.key_points[row] = round(cm, 1)
            self.list.item(row).setText(self._line(row + 1, cm))

    def add_here(self):
        if self.here is None:
            self.w.say("The slider position is not known yet.")
            return
        self.s.key_points.append(round(self.here, 1))
        self._fill(len(self.s.key_points) - 1)

    def delete(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.s.key_points):
            del self.s.key_points[row]
            self._fill(row)

    def move(self, step):
        row, points = self.list.currentRow(), self.s.key_points
        other = row + step
        if 0 <= row < len(points) and 0 <= other < len(points):
            points[row], points[other] = points[other], points[row]
            self._fill(other)

    def go_to(self):
        row = self.list.currentRow()
        if not 0 <= row < len(self.s.key_points):
            return
        cm = self.s.key_points[row]
        window = self.rig.slide_window()
        if window is None or not window[0] <= cm <= window[1]:
            self.w.say(f"{cm:.1f} cm is outside the rail range.")
            return
        if self.w.confirm(f"The slider will drive to point {row + 1} ({cm:.1f} cm). Is the path clear?"):
            self.rig.slide_to(cm)

    # ---- the run -----------------------------------------------------------

    def plan(self):
        s = self.s
        return keys.Plan(list(s.key_points), s.key_mode, s.key_speed, s.key_ease, s.key_slow_cm, s.key_dwell)

    def play_or_stop(self):
        if self.running:
            self.w.stop_all()
        else:
            self.play()

    def refuse(self, why):
        logging.info("keys refused: %s", why)
        self.status.setText(why)
        self.w.warn(why)

    def play(self):
        window = self.rig.slide_window()
        outside = [i for i, p in enumerate(self.s.key_points) if self._outside(p)]
        if outside and window is not None:
            names = ", ".join(str(i + 1) for i in outside)
            if not self.w.confirm(f"Point {names} lie outside the rail range ({window[0]:.1f} … {window[1]:.1f} cm: "
                                  f"the marked ends less a 2 cm margin).\n\nMove them to the nearest position "
                                  f"inside the range?"):
                return
            for i in outside:
                self.s.key_points[i] = round(min(max(self.s.key_points[i], window[0]), window[1]), 1)
            self._fill(outside[0])
        plan = self.plan()
        why = keys.problem(plan, window)
        if why:
            self.refuse(why)
            return
        text = keys.describe(plan, self.here)
        if self.rig.armed:
            text = text.replace("\n\nIs the whole path clear?",
                                "\nTracking is on: the head goes on following the subject.\n\nIs the whole path clear?")
        if not self.w.confirm(text):
            return
        self.w.setFocus()                           # so that Space stops
        logging.info("keys play: %s", plan)
        if self.rig.play_keys(plan):
            self.running = True
            self.status.setText("Starting… Space or Stop ends it.")
            self._enable()
        else:
            self.status.setText("It did not start: see the message at the bottom of the window.")

    def _live(self):
        """Speed, slowing and wait take effect at once while the slider is driving."""
        if self.running:
            self.rig.update_keys(self.plan())

    def on_position(self, cm):
        self.here = cm

    def on_progress(self, data):
        if not self.running:
            return
        n, target = data["index"] + 1, data["target"]
        where = "" if data["position"] is None else f", now {data['position']:.1f} cm"
        if data["phase"] == "hold":
            self.status.setText(f"Waiting at point {n}. Space stops.")
        elif target is not None:
            self.status.setText(f"Driving to point {n} ({target:.1f} cm{where}). Space stops.")

    def on_done(self, data):
        self.running = False
        logging.info("keys done: %s", data)
        if data["ok"]:
            self.status.setText("Finished: the slider stopped at the last point.")
        elif data["error"]:
            self.status.setText(data["error"])
        else:
            self.status.setText("Stopped.")
        self._enable()

    def _enable(self):
        idle = not self.running
        n, row = len(self.s.key_points), self.list.currentRow()
        need = 2 if self.s.key_mode != "once" else 1
        self.play_button.setEnabled(not idle or n >= need)
        self.play_button.setText("●  Playing: press to stop" if not idle else "▶  Play")
        self.play_button.setProperty("variant", "active" if not idle else "primary")
        self.play_button.style().unpolish(self.play_button)
        self.play_button.style().polish(self.play_button)
        self.add_button.setEnabled(idle)
        for b in (self.delete_button, self.go_button):
            b.setEnabled(idle and 0 <= row < n)
        self.up_button.setEnabled(idle and row > 0)
        self.down_button.setEnabled(idle and 0 <= row < n - 1)
        self.value.setEnabled(idle and 0 <= row < n)
        self.list.setEnabled(idle)

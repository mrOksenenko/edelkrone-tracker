"""Two points on the Slider tab: set them where the carriage stands, then let it travel between them.

The points live as long as the connection: nothing is saved."""
from __future__ import annotations

import logging

from PySide6.QtWidgets import QHBoxLayout

import theme
from engine import keys

NAMES = ("A", "B")
MODES = ("once", "loop")
MODE_TITLES = ("Once: A → B", "Loop: A ↔ B")
MIN_GAP = 1.0          # cm: two points closer than this are the same place
NOT_MOVED = ("The position did not change. If you moved the carriage by hand, the slider did not report it: "
             "move it with the hold buttons.")


class KeysCard(theme.Card):
    def __init__(self, window):
        super().__init__("Points A and B", "Move the carriage (with the buttons or by hand) and set a point. "
                                           "Head tracking keeps working while it travels.")
        self.w, self.s, self.rig = window, window.s, window.rig
        self.points = dict.fromkeys(NAMES)
        self.running = False
        self.here = None                 # last position the slider reported, cm

        self.labels, self.set_buttons, self.go_buttons, self.delete_buttons = {}, {}, {}, {}
        for name in NAMES:
            line = QHBoxLayout()
            line.setSpacing(8)
            self.labels[name] = theme.label("")
            line.addWidget(self.labels[name], 1)
            self.set_buttons[name] = theme.button("Set here", on_click=lambda _=False, n=name: self.set_point(n))
            self.go_buttons[name] = theme.button("Go to it", on_click=lambda _=False, n=name: self.go_to(n))
            self.delete_buttons[name] = theme.button("Delete", on_click=lambda _=False, n=name: self.delete(n))
            for b in (self.set_buttons[name], self.go_buttons[name], self.delete_buttons[name]):
                line.addWidget(b)
            self.body.addLayout(line)

        if self.s.key_mode not in MODES:
            self.s.key_mode = "loop"
        self.mode = self.add(theme.Segmented(list(MODE_TITLES)))
        self.mode.select(MODES.index(self.s.key_mode))
        self.mode.chosen.connect(lambda i: setattr(self.s, "key_mode", MODES[i]))
        self.add(window.slider("Speed", "key_speed", 0.1, 1.0, 0.05))
        self.ease = self.add(window.check("Slow down into every point", "key_ease"))
        self.add(window.slider("Slowing starts this far before a point, cm", "key_slow_cm", 2, 30, 1))
        self.add(window.slider("Wait at every point, s", "key_dwell", 0, 10, 0.5))
        for key in ("key_speed", "key_slow_cm", "key_dwell"):       # these may be changed during a run
            window.sliders[key][0].valueChanged.connect(lambda _: self._live())
        self.ease.toggled.connect(lambda _: self._live())

        self.play_button = theme.button("▶  Play", "primary", self.play_or_stop)
        self.stop_button = theme.button("Stop  (Space)", "destructive", window.stop_all)
        self.row(self.play_button, self.stop_button)
        self.status = self.add(theme.label("", "muted", wrap=True))
        self._show()

    # ---- the points --------------------------------------------------------

    def set_point(self, name):
        if self.here is None:
            self.w.warn("The slider does not report its position, so the point cannot be set.")
            return
        self.points[name] = round(self.here, 1)
        self._show()
        other = self.points[NAMES[1 - NAMES.index(name)]]
        if other is not None and abs(other - self.points[name]) < MIN_GAP:
            self.status.setText(NOT_MOVED)
            self.w.warn(NOT_MOVED)
        else:
            self.status.setText("")

    def delete(self, name):
        self.points[name] = None
        self._show()

    def clear(self):
        """Another connection (or none): the old numbers may mean other places."""
        self.points = dict.fromkeys(NAMES)
        self.running = False
        self.status.setText("")
        self._show()

    def _ready(self):
        a, b = (self.points[n] for n in NAMES)
        return a is not None and b is not None and abs(a - b) >= MIN_GAP

    def _show(self):
        """The rows and the buttons, and the working stretch for the engine."""
        a, b = (self.points[n] for n in NAMES)
        self.rig.span = (min(a, b), max(a, b)) if self._ready() else None
        idle = not self.running
        for name in NAMES:
            cm = self.points[name]
            self.labels[name].setText(f"{name}      " + ("not set" if cm is None else f"{cm:+.1f} cm"))
            self.set_buttons[name].setEnabled(idle)
            self.go_buttons[name].setEnabled(idle and cm is not None)
            self.delete_buttons[name].setEnabled(idle and cm is not None)
        self.play_button.setEnabled(not idle or self._ready())
        self.play_button.setText("▶  Play" if idle else "●  Playing: press to stop")
        self.play_button.setProperty("variant", "primary" if idle else "active")
        self.play_button.style().unpolish(self.play_button)
        self.play_button.style().polish(self.play_button)

    # ---- the run -----------------------------------------------------------

    def plan(self):
        s = self.s
        return keys.Plan([self.points[n] for n in NAMES], s.key_mode, s.key_speed, s.key_ease, s.key_slow_cm,
                         s.key_dwell)

    def play_or_stop(self):
        if self.running:
            self.w.stop_all()
        elif self._ready():
            self._start(self.plan(), keys.describe(self.plan(), self.here))

    def go_to(self, name):
        cm = self.points[name]
        if cm is None:
            return
        s = self.s
        plan = keys.Plan([cm], "once", s.key_speed, s.key_ease, s.key_slow_cm, 0.0)
        self._start(plan, f"The slider will drive to point {name} ({cm:.1f} cm). Is the path clear?")

    def _start(self, plan, question):
        if self.here is None:
            self.w.warn("The slider does not report its position, so it is not moved.")
            return
        if self.rig.armed:
            question += "\n\nTracking is on: the head goes on following the subject."
        if not self.w.confirm(question):
            return
        self.w.setFocus()                           # so that Space stops
        logging.info("keys play: %s", plan)
        if self.rig.play_keys(plan):
            self.running = True
            self.status.setText("Starting… Space or Stop ends it.")
            self._show()
        else:
            self.status.setText("It did not start: see the message at the bottom of the window.")

    def _live(self):
        """Speed, slowing and wait take effect at once while the slider is driving."""
        if self.running and self._ready():
            self.rig.update_keys(self.plan())

    def on_position(self, cm):
        self.here = cm

    def on_progress(self, data):
        if not self.running:
            return
        if data["phase"] == "hold":
            self.status.setText("Waiting at the point. Space stops.")
        elif data["target"] is not None:
            where = "" if data["position"] is None else f", now {data['position']:.1f} cm"
            self.status.setText(f"Driving to {data['target']:.1f} cm{where}. Space stops.")

    def on_done(self, data):
        self.running = False
        logging.info("keys done: %s", data)
        if data["ok"]:
            self.status.setText("Finished: the slider stopped at the point.")
        else:
            self.status.setText(data["error"] or "Stopped.")
        self._show()

"""From detected boxes to speed commands. No camera and no hardware here, so it is testable."""
from __future__ import annotations

import functools
import threading
from dataclasses import dataclass

from .settings import Settings

LOST_AFTER = 0.25     # seconds without a detection before the target counts as lost


@dataclass
class Command:
    pan: float = 0.0       # + turns towards the right of the picture
    tilt: float = 0.0      # + turns up
    slide: float = 0.0     # - towards the person
    search: int = 0        # +-1: look for the target, starting in this direction


@dataclass
class View:
    box: tuple | None
    point: tuple | None    # the point being steered to the target, pixels
    state: str             # "tracking" | "following" | "searching" | "lost" | "idle"
    size_error: float = 0.0


def locked(method):
    """The window and the camera thread both talk to the tracker."""
    @functools.wraps(method)
    def inner(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return inner


class Tracker:
    def __init__(self, settings: Settings):
        self.s = settings
        self.lock = threading.RLock()
        self.reset()

    @locked
    def reset(self):
        self.box = None
        self.last_seen = 0.0
        self.last_t = None
        self.prev_err = (0.0, 0.0)
        self.out = [0.0, 0.0]           # smoothed pan, tilt
        self.last_cmd = (0.0, 0.0)      # for carrying on after a loss
        self.ref_size = self.size = None
        self.sliding = False
        self.pick_point = None

    @locked
    def reset_distance(self):
        """Take the current size of the person as the distance to keep."""
        self.ref_size = None
        self.sliding = False

    @locked
    def pick(self, x: float, y: float):
        """Switch to the person nearest to this pixel."""
        self.pick_point = (x, y)

    def _choose(self, boxes):
        def centre(b):
            return b[0] + b[2] / 2, b[1] + b[3] / 2

        anchor = self.pick_point or (centre(self.box) if self.box else None)
        if anchor is None:
            return max(boxes, key=lambda b: b[2] * b[3])
        self.pick_point = None
        return min(boxes, key=lambda b: (centre(b)[0] - anchor[0]) ** 2 + (centre(b)[1] - anchor[1]) ** 2)

    def _shape(self, err, prev, dt):
        s = self.s
        if abs(err) < s.deadzone:
            return 0.0
        d = (err - prev) / dt if dt > 0 else 0.0
        u = s.response * err + s.damping * max(-3.0, min(3.0, d))
        if u * err <= 0:                  # damping may brake, never reverse
            return 0.0
        mag = min(abs(u), s.max_speed)
        if mag < s.min_speed:
            mag = min(s.min_speed, s.max_speed)
        return mag if u > 0 else -mag

    @locked
    def update(self, boxes, w: int, h: int, now: float, armed: bool, fresh: bool = True):
        s = self.s
        dt = 0.0 if self.last_t is None else now - self.last_t
        self.last_t = now
        if not armed:
            self.ref_size = None
            self.sliding = False
            self.last_cmd = (0.0, 0.0)
            self.out = [0.0, 0.0]

        if boxes and fresh:
            self.box = tuple(self._choose(boxes))
            self.last_seen = now
        seen = self.box is not None and fresh and now - self.last_seen <= LOST_AFTER

        if not seen:
            return self._lost(now, armed, fresh)

        x, y, bw, bh = self.box
        point = (x + bw / 2, y + bh * (s.body_point if s.mode == "person" else 0.5))
        ex = (point[0] - s.target_x * w) / (w / 2)      # + : right of the target spot
        ey = (point[1] - s.target_y * h) / (h / 2)      # + : below it
        raw = (self._shape(ex, self.prev_err[0], dt) * (-1 if s.invert_pan else 1),
               -self._shape(ey, self.prev_err[1], dt) * (-1 if s.invert_tilt else 1))
        self.prev_err = (ex, ey)

        for i, target in enumerate(raw):
            tau = s.smoothness if target else s.smoothness * 0.3    # stop quicker than start
            alpha = 1.0 if tau <= 0 else max(dt, 0.0) / (max(dt, 0.0) + tau)
            self.out[i] += (target - self.out[i]) * alpha
            if not target and abs(self.out[i]) < 0.02:
                self.out[i] = 0.0
        self.last_cmd = (self.out[0], self.out[1])

        slide, size_err = self._slide(w, h, armed)
        return Command(self.out[0], self.out[1], slide, 0), View(self.box, point, "tracking", size_err)

    def _slide(self, w, h, armed):
        s = self.s
        x, y, bw, bh = self.box
        dim = bh if s.mode == "person" else bw      # body height does not change when turning round
        self.size = dim if self.size is None else 0.6 * self.size + 0.4 * dim
        if not armed or not s.slide_follow:
            return 0.0, 0.0
        if self.ref_size is None:
            self.ref_size = self.size
        err = (self.ref_size - self.size) / self.ref_size     # + : got smaller, moved away
        self.sliding = abs(err) > (s.slide_deadzone / 2 if self.sliding else s.slide_deadzone)
        if s.mode == "person" and y + bh > 0.97 * h and err > 0:
            self.sliding = False          # cut off by the frame: the height says nothing about distance
        if not self.sliding:
            return 0.0, err
        mag = max(s.slide_min_speed, min(s.slide_speed, abs(err)))
        cmd = -mag if err > 0 else mag
        return (-cmd if s.invert_slide else cmd), err

    def _lost(self, now, armed, fresh):
        s = self.s
        self.out = [0.0, 0.0]
        self.prev_err = (0.0, 0.0)
        self.size = None
        self.sliding = False
        gone = now - self.last_seen
        if gone > LOST_AFTER + s.follow_time:
            self.box = None              # next detection: take whoever is there
        if not fresh or not armed or not self.last_seen:
            return Command(), View(None, None, "idle" if not armed else "lost")
        pan, tilt = self.last_cmd
        sign = lambda v: (v > 0.02) - (v < -0.02)
        if gone <= LOST_AFTER + s.follow_time and (sign(pan) or sign(tilt)):
            return (Command(s.search_speed * sign(pan), s.search_speed * sign(tilt)),
                    View(None, None, "following"))
        if s.search_enabled and gone <= s.search_time:
            return Command(search=-1 if pan < -0.02 else 1), View(None, None, "searching")
        return Command(), View(None, None, "lost")

"""From detected boxes to speed commands. No camera and no hardware here, so it is testable."""
from __future__ import annotations

import functools
import math
import threading
from collections import deque
from dataclasses import dataclass

from .settings import Settings

LOST_AFTER = 0.25     # seconds without a detection before the target counts as lost
ALPHA, BETA = 0.5, 0.15   # the speed filter: how much of each new measurement it takes
ROOM_TIME = 1.5       # s: how slowly the space in front of a moving subject builds up
CLOSE = 0.8           # how fast an offset is closed (per second) for one unit of "response"
VS_TAU = 0.5          # s: smoothing of the subject's own speed while it speeds up
VS_TAU_DOWN = 0.2     # s: and while it slows down, so that a stop is noticed quickly
HORIZON = 0.4         # how much of the head's delay a moving subject is allowed for (1 = all of it)
SMOOTH_CAP = 0.3      # s: with the head model the head's own lag smooths already; smoothing beyond this only delays
TILT_DEADZONE = 1.5   # the picture jumps more up and down (steps, a changing box) than sideways: calmer tilt
TILT_FOLLOW = 0.5
MIN_FOLLOW = 0.02     # half pictures per second: slower than this the subject counts as standing
HALF_DEG = (31.7, 17.8)   # half the angle of the picture, sideways and up-down, until the app says better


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
    err: tuple = (0.0, 0.0)  # offset from the target spot, in half pictures: + is right of it / below it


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
        self.frame = (0.0, 0.0, 1.0, 1.0)   # the area "position in frame" refers to (x, y, w, h of the picture)
        self.half = HALF_DEG                # half the picture in degrees, sideways and up-down
        self.reset()

    @locked
    def reset(self):
        self.box = None
        self.last_seen = 0.0
        self.last_t = None
        self.pe = [0.0, 0.0]            # filtered offset and its speed (half pictures per second)
        self.vel = [0.0, 0.0]
        self.pe_ready = False
        self.integ = [0.0, 0.0]         # what the steady lag has added up to, per axis
        self.cvel = (0.0, 0.0)          # how the chosen box moves, pixels per second: tells people apart
        self.room = 0.0                 # shift of the target spot, space in front of a moving subject
        self.hist = deque()             # what was sent: (time, pan, tilt, how long), the sign of the offset
        self.vs = [0.0, 0.0]            # the subject's own speed, half pictures per second
        self.target_c = [0.0, 0.0]      # the speed the last step aimed for, before smoothing
        self.out = [0.0, 0.0]           # smoothed pan, tilt
        self.last_cmd = (0.0, 0.0)      # for carrying on after a loss
        self.ref_size = self.size = None
        self.size_frac, self.size_ok = None, False     # the person's size as a fraction of the picture, and whether to trust it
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

    def _choose(self, boxes, now):
        """Which box is the person being followed.

        With nobody chosen yet: the biggest. Afterwards the box that fits best where the chosen one
        would be by now (its centre moved on with its speed) and has about its size, so that two people
        crossing do not swap."""
        def centre(b):
            return b[0] + b[2] / 2, b[1] + b[3] / 2

        if self.pick_point:
            anchor, self.pick_point = self.pick_point, None
            self.cvel = (0.0, 0.0)
            return min(boxes, key=lambda b: (centre(b)[0] - anchor[0]) ** 2 + (centre(b)[1] - anchor[1]) ** 2)
        if self.box is None:
            return max(boxes, key=lambda b: b[2] * b[3])
        px, py = centre(self.box)
        ahead = min(max(now - self.last_seen, 0.0), 0.5)
        px, py = px + self.cvel[0] * ahead, py + self.cvel[1] * ahead
        size = max(self.box[3], 1.0)

        def cost(b):
            cx, cy = centre(b)
            return math.hypot(cx - px, cy - py) / size + 0.6 * abs(math.log(max(b[3], 1.0) / size))

        return min(boxes, key=cost)

    def _speed_of(self, axis, err, dt):
        """The offset's speed, smoothed: a box that jitters must not look like a moving person."""
        if dt <= 0 or dt > 0.5 or not self.pe_ready:
            self.pe[axis], self.vel[axis] = err, 0.0
            return 0.0
        predicted = self.pe[axis] + self.vel[axis] * dt
        miss = err - predicted
        if abs(miss) > 0.6:                    # a jump: another person, or a new start
            self.pe[axis], self.vel[axis] = err, 0.0
            return 0.0
        self.pe[axis] = predicted + ALPHA * miss
        self.vel[axis] += BETA / dt * miss
        return self.vel[axis]

    def _shape(self, axis, err, vel, dt):
        """Speed for an offset `err` that changes at `vel`: aims where the subject will be `lead_time` on.

        A subject that walks at a steady speed leaves a steady offset behind a purely proportional head
        (it needs the offset to make its speed). The `lag_fix` part adds up that offset and so takes it out."""
        s = self.s
        aim = max(-1.2, min(1.2, err + s.lead_time * vel))
        if abs(aim) < s.deadzone:
            self.integ[axis] *= math.exp(-max(dt, 0.0) / 1.0)
            return 0.0
        if self.integ[axis] * err < 0:        # crossed the target spot: start over, no overshoot
            self.integ[axis] = 0.0
        cap = 0.5 * s.max_speed / s.lag_fix if s.lag_fix > 0 else 0.0
        self.integ[axis] = max(-cap, min(cap, self.integ[axis] + err * min(max(dt, 0.0), 0.2)))
        u = s.response * aim + s.damping * max(-3.0, min(3.0, vel)) + s.lag_fix * self.integ[axis]
        if u * aim <= 0:                  # damping may brake, never reverse
            return 0.0
        mag = min(abs(u), s.max_speed)
        if mag < s.min_speed:
            mag = min(s.min_speed, s.max_speed)
        return mag if u > 0 else -mag

    def _signs(self):
        s = self.s
        return (-1.0 if s.invert_pan else 1.0), (-1.0 if s.invert_tilt else 1.0)

    def _dl(self):
        """The delay and the lag of the head: of the stick, or of the numeric targets."""
        s = self.s
        return (s.num_delay, s.num_lag + s.num_smooth) if s.numeric_follow else (s.head_delay, s.head_lag)

    def _committed(self, now):
        """What the head has been told and the picture does not show yet.

        Returns, per axis, the offset change still to come and the speed the head turns at now, both in
        units of "command times seconds". A command takes `head_delay` to show and then the head gets up to
        speed with a lag, so a head steered by the picture alone always goes on too long."""
        s = self.s
        delay, lag = self._dl()
        delay, lag = max(delay, 0.0), max(lag, 0.05)
        while self.hist and now - self.hist[0][0] > delay + 6 * lag:
            self.hist.popleft()
        pend, speed = [0.0, 0.0], [0.0, 0.0]
        for t0, c0, c1, span in self.hist:
            age = now - t0
            if age < delay:
                u, k = 1.0, 0.0
            else:
                u = math.exp(-(age - delay) / lag)
                k = u / lag
            pend[0] += c0 * span * u
            pend[1] += c1 * span * u
            speed[0] += c0 * span * k
            speed[1] += c1 * span * k
        return pend, speed

    def _steer(self, axis, e, vs, gain, dt):
        """Speed command for an offset `e` (what is left once the commands under way have done their work),
        a subject that moves at `vs` and a head that turns `gain` half pictures per second at full command."""
        s = self.s
        dz = s.deadzone * (TILT_DEADZONE if axis else 1.0)
        soft = e - max(-dz, min(dz, e))            # nothing inside the dead zone, then it grows from zero
        walks = min(1.0, max(0.0, (abs(vs) - MIN_FOLLOW) / 0.03))
        ff = s.follow_path * (TILT_FOLLOW if axis else 1.0) * walks * vs / gain
        if self.integ[axis] * soft < 0:
            self.integ[axis] = 0.0
        if soft == 0.0:
            self.integ[axis] *= math.exp(-max(dt, 0.0) / 1.0)
        else:
            cap = 0.5 * s.max_speed / s.lag_fix if s.lag_fix > 0 else 0.0
            self.integ[axis] = max(-cap, min(cap, self.integ[axis] + soft * min(max(dt, 0.0), 0.2)))
        u = CLOSE * s.response * soft / gain + ff + s.lag_fix * self.integ[axis]
        mag = min(abs(u), s.max_speed)
        if mag < 0.005:
            return 0.0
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
            self.room = 0.0
            self.hist.clear()
            self.target_c = [0.0, 0.0]

        if boxes and fresh:
            chosen = tuple(self._choose(boxes, now))
            gap = now - self.last_seen
            if self.box is not None and 0 < gap < 0.3:        # the same person: learn how it moves
                v = ((chosen[0] + chosen[2] / 2 - self.box[0] - self.box[2] / 2) / gap,
                     (chosen[1] + chosen[3] / 2 - self.box[1] - self.box[3] / 2) / gap)
                self.cvel = (0.7 * self.cvel[0] + 0.3 * v[0], 0.7 * self.cvel[1] + 0.3 * v[1])
            else:
                self.cvel = (0.0, 0.0)
            self.box = chosen
            self.last_seen = now
        seen = self.box is not None and fresh and now - self.last_seen <= LOST_AFTER

        if not seen:
            return self._lost(now, armed, fresh, dt)

        x, y, bw, bh = self.box
        point = (x + bw / 2, y + bh * (s.body_point if s.mode == "person" else 0.5))
        fx, fy, fw, fh = self.frame
        tx = min(0.95, max(0.05, fx + (s.target_x + self.room) * fw))      # in the picture, 0..1
        ty = min(0.95, max(0.05, fy + s.target_y * fh))
        ex = (point[0] - tx * w) / (w / 2)      # + : right of the target spot
        ey = (point[1] - ty * h) / (h / 2)      # + : below it
        vx, vy = self._speed_of(0, ex, dt), self._speed_of(1, ey, dt)
        self.pe_ready = True
        sign_pan, sign_tilt = self._signs()

        if s.head_model:
            gain = (max(s.head_dps, 1.0) / self.half[0], max(s.head_dps, 1.0) / self.half[1])
            pend, speed = self._committed(now)
            tau = min(s.smoothness, SMOOTH_CAP)
            horizon = HORIZON * (sum(self._dl()) + tau)
            sent = (self.out[0] * sign_pan, -self.out[1] * sign_tilt)          # as offsets see it
            err = []
            for i, (e, v) in enumerate(((ex, vx), (ey, vy))):
                coming = pend[i] + tau * (self.target_c[i] - sent[i])           # told, or about to be
                err.append(e - gain[i] * coming + self.vs[i] * horizon)     # where it will be, minus what is on its way
                raw_speed = v + gain[i] * speed[i]                              # the subject's own speed
                tau_v = VS_TAU_DOWN if abs(raw_speed) < abs(self.vs[i]) else VS_TAU
                self.vs[i] += (raw_speed - self.vs[i]) * (dt / (dt + tau_v) if dt > 0 else 0.0)
            c = (self._steer(0, err[0], self.vs[0], gain[0], dt), self._steer(1, err[1], self.vs[1], gain[1], dt))
            shaped = (c[0], -c[1])
        else:
            c = (self._shape(0, ex, vx, dt), self._shape(1, ey, vy, dt))
            shaped = (c[0], -c[1])
        self.target_c = [c[0], c[1]]
        raw = (shaped[0] * sign_pan, shaped[1] * sign_tilt)

        for i, target in enumerate(raw):
            tau = min(s.smoothness, SMOOTH_CAP) if s.head_model else (s.smoothness if target else s.smoothness * 0.3)
            alpha = 1.0 if tau <= 0 else max(dt, 0.0) / (max(dt, 0.0) + tau)
            new = self.out[i] + (target - self.out[i]) * alpha
            if s.max_accel < 9.99 and dt > 0:          # an even, unhurried change of speed
                step = s.max_accel * dt
                new = self.out[i] + max(-step, min(step, new - self.out[i]))
            self.out[i] = new
            if not target and abs(self.out[i]) < 0.02:
                self.out[i] = 0.0
        self.last_cmd = (self.out[0], self.out[1])
        if dt > 0:
            self.hist.append((now + dt / 2, self.out[0] * sign_pan, -self.out[1] * sign_tilt, min(dt, 0.2)))
        self._make_room(shaped[0], dt)

        slide, size_err = self._slide(w, h, armed)
        whole = h if s.mode in ("person", "object") else w
        self.size_frac = self.size / whole if self.size else None
        self.size_ok = self.size_frac is not None and not (s.mode == "person" and (y + bh > 0.97 * h or y < 0.01 * h))
        return Command(self.out[0], self.out[1], slide, 0), View(self.box, point, "tracking", size_err, (ex, ey))

    def _make_room(self, pan, dt):
        """Space in front of a subject that walks: the spot it is held on moves against its direction."""
        s = self.s
        want = 0.0
        if s.lead_room > 0 and s.max_speed > 0:
            want = -s.lead_room * max(-1.0, min(1.0, pan / s.max_speed))
        self.room += (want - self.room) * (dt / (dt + ROOM_TIME)) if dt > 0 else 0.0

    def _slide(self, w, h, armed):
        s = self.s
        x, y, bw, bh = self.box
        dim = bh if s.mode in ("person", "object") else bw      # body height does not change when turning round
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

    def _lost(self, now, armed, fresh, dt=0.0):
        s = self.s
        self.out = [0.0, 0.0]
        self.pe_ready = False
        self.vel = [0.0, 0.0]
        self.integ = [0.0, 0.0]
        self.size = None
        self.size_frac, self.size_ok = None, False
        self.sliding = False
        gone = now - self.last_seen
        if gone > LOST_AFTER + s.follow_time:
            self.box = None              # next detection: take whoever is there
            self.vs = [0.0, 0.0]
            self.hist.clear()
            self.target_c = [0.0, 0.0]
        if not fresh or not armed or not self.last_seen:
            return Command(), View(None, None, "idle" if not armed else "lost")
        pan, tilt = self.last_cmd
        sign = lambda v: (v > 0.02) - (v < -0.02)
        if gone <= LOST_AFTER + s.follow_time and (sign(pan) or sign(tilt)):
            if s.head_model and max(abs(v) for v in self.vs) > 0.03:
                # on along the path the subject was taking, slower and slower: it left the picture on a line
                fade = max(0.0, 1.0 - gone / (LOST_AFTER + s.follow_time))
                gain = (max(s.head_dps, 1.0) / self.half[0], max(s.head_dps, 1.0) / self.half[1])
                c = [max(-s.max_speed, min(s.max_speed, s.follow_path * fade * self.vs[i] / gain[i])) for i in (0, 1)]
                sign_pan, sign_tilt = self._signs()
                if dt > 0:
                    self.hist.append((now, c[0], c[1], min(dt, 0.2)))
                return (Command(c[0] * sign_pan, -c[1] * sign_tilt), View(None, None, "following"))
            return (Command(s.search_speed * sign(pan), s.search_speed * sign(tilt)),
                    View(None, None, "following"))
        if s.search_enabled and gone <= s.search_time:
            return Command(search=-1 if pan < -0.02 else 1), View(None, None, "searching")
        return Command(), View(None, None, "lost")

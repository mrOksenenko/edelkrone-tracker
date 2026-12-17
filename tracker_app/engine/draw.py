"""Drawing on a wall with the head's laser, for a long-exposure photo.

Everything here works in degrees around the spot the laser points at when drawing starts
(x to the right, y up). `Plot` is a state machine: the rig feeds it the time and the head's
position and gets back joystick speeds and whether the laser should be on. No hardware here.

The joystick takes a speed, not a position. How many degrees per second that means, and how late
the reported position is (most of a second on a real HeadPLUS), is not known in advance, so a plot
begins by nudging each axis (laser off) and measuring both. While drawing, the position is taken
to be the last reading plus what has been commanded since that reading was true.
"""
from __future__ import annotations

import math

from . import font

MAX_WIDTH_DEG = 60.0
MAX_HEIGHT_DEG = 36.0
STEP_DEG = 0.25             # path resolution
CORNER_DEG = 60.0           # a sharper turn than this is stopped at, not rounded

PROBE_SECONDS = 3.0
PROBE_SKIP = 1.4            # the start of a nudge: late readings, motor speeding up
SETTLE = 0.4
LIGHT = 0.6                 # laser switched on, give it time before moving
DOT = 0.4
LEAD = 3.0                  # "open the shutter" this long before the first stroke
PROBE_DEG = 5.0             # a nudge this large is enough to measure
MAX_DELAY = 1.5             # seconds between a command and seeing its effect
ARRIVED = 0.15              # degrees
STUCK_SECONDS = 4.0
DEFAULT_RATE = 30.0         # degrees per second at full stick, until measured
SHUTTERS = (2, 4, 8, 15, 30)


def _wrap(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def plan(text: str, height_cm: float, distance_m: float):
    """Text -> (strokes in degrees, (width_cm, height_cm) on the wall). Raises ValueError."""
    strokes = font.text_strokes(text)
    if not strokes:
        raise ValueError("Type a letter or a word.")
    if height_cm <= 0 or distance_m <= 0:
        raise ValueError("Letter height and distance must be above zero.")
    scale, wall = height_cm / font.HEIGHT, distance_m * 100.0
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def angles(x, y):
        x, y = (x - mid_x) * scale, (y - mid_y) * scale
        return math.degrees(math.atan2(x, wall)), math.degrees(math.atan2(y, math.hypot(wall, x)))

    out = []
    for stroke in strokes:
        points = [angles(*stroke[0])]
        for a, b in zip(stroke, stroke[1:]):
            n = max(1, math.ceil(_dist(angles(*a), angles(*b)) / STEP_DEG))
            points += [angles(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                       for i in range(1, n + 1)]
        out.append(points)
    width = max(p[0] for s in out for p in s) - min(p[0] for s in out for p in s)
    height = max(p[1] for s in out for p in s) - min(p[1] for s in out for p in s)
    if width > MAX_WIDTH_DEG or height > MAX_HEIGHT_DEG:
        raise ValueError("Too big for this distance: make the letters smaller or move the head further "
                         "from the wall.")
    return out, ((max(xs) - min(xs)) * scale, (max(ys) - min(ys)) * scale)


def height_for_width(text: str, width_cm: float) -> float:
    """The letter height that makes the whole line this wide on the wall. Raises ValueError."""
    xs = [x for stroke in font.text_strokes(text) for x, _ in stroke]
    if not xs or max(xs) == min(xs):
        raise ValueError("This drawing has no width: give the letter height instead.")
    return width_cm * font.HEIGHT / (max(xs) - min(xs))


def pieces(stroke):
    """A stroke cut at its sharp corners."""
    out, current = [], [stroke[0]]
    for i in range(1, len(stroke)):
        current.append(stroke[i])
        if i == len(stroke) - 1:
            break
        a, b, c = stroke[i - 1], stroke[i], stroke[i + 1]
        turn = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
        if abs(_wrap(math.degrees(turn))) > CORNER_DEG:
            out.append(current)
            current = [b]
    out.append(current)
    return out


def estimate(strokes, speed: float, rate: float = 0.0) -> float:
    """Seconds the shutter has to stay open: from "open it" until the laser goes out."""
    v = speed * (rate or DEFAULT_RATE)
    total, here = LEAD, (0.0, 0.0)
    for stroke in strokes:
        total += _dist(here, stroke[0]) / v + 0.8 + SETTLE + LIGHT
        if len(stroke) == 1:
            total += DOT
        for piece in pieces(stroke) if len(stroke) > 1 else []:
            total += sum(_dist(a, b) for a, b in zip(piece, piece[1:])) / v + 0.5
        here = stroke[-1]
    return total


def shutter(seconds: float) -> tuple[int, bool]:
    """Exposure to set for a drawing of this length: (seconds, needs Bulb)."""
    need = seconds * 1.1 + 1.0
    for s in SHUTTERS:
        if need <= s:
            return s, False
    return math.ceil(need), True


class Plot:
    """One run over the strokes. `light=False` rehearses: the same motion with the laser off."""

    def __init__(self, strokes, speed: float, light: bool = True):
        self.strokes, self.speed, self.light = strokes, speed, light
        self.cancelled = False
        self.done = False
        self.error = ""
        self.phase = "measure"           # measure | move | ready | draw | home
        self.laser = False
        self.position = (0.0, 0.0)
        self.countdown = 0.0
        self.seconds = None              # measured exposure window, once the last stroke is finished
        self.stroke = 0
        self.rate = [0.0, 0.0]           # measured degrees per second at full stick
        self._sign = [1.0, 1.0]
        self._raw0 = None
        self.delay = 0.0                 # measured, seconds
        self._delays = []
        self._sent = []                  # (time, degrees per second right, up) of recent ticks
        xs = [p[0] for s in strokes for p in s] + [0.0]
        ys = [p[1] for s in strokes for p in s] + [0.0]
        self._box = (min(xs) - 12.0, max(xs) + 12.0, min(ys) - 12.0, max(ys) + 12.0)
        self._now = 0.0
        self._cue = None
        self._moved_at = None            # watchdog: last time the head was seen moving
        self._seen = (0.0, 0.0)
        self._script = self._run()

    @property
    def progress(self) -> float:
        return min(1.0, self.stroke / max(1, len(self.strokes)))

    def step(self, now: float, pan_deg, tilt_deg) -> tuple[float, float]:
        """One tick. Returns joystick speeds (right, up); read `laser`, `done` and `error` after it."""
        if self.done:
            return 0.0, 0.0
        self._now = now
        if self.cancelled:
            return self._finish("")
        if pan_deg is None or tilt_deg is None:
            return self._finish("The head does not report its position.")
        if self._raw0 is None:
            self._raw0 = (pan_deg, tilt_deg)
            command = next(self._script)
        else:
            self.position = tuple(_wrap(raw - raw0) * sign for raw, raw0, sign in
                                  zip((pan_deg, tilt_deg), self._raw0, self._sign))
            x, y = self.position
            if self.phase != "measure" and not (self._box[0] <= x <= self._box[1]
                                                and self._box[2] <= y <= self._box[3]):
                return self._finish("The head left the drawing area: stopped.")
            try:
                command = self._script.send(None)
            except StopIteration:
                return self._finish(self.error)
        if self.done or self.error:
            return self._finish(self.error)
        if command == (0.0, 0.0) or self._moved_at is None or _dist(self.position, self._seen) > 0.1:
            self._moved_at, self._seen = now, self.position
        elif now - self._moved_at > STUCK_SECONDS:
            return self._finish("The head does not move. Raise the drawing speed and try again.")
        self._sent = [c for c in self._sent if c[0] > now - MAX_DELAY - 0.5]
        self._sent.append((now, command[0] * self.rate[0], command[1] * self.rate[1]))
        return command

    def _finish(self, error):
        self.done, self.error, self.laser = True, error, False
        return 0.0, 0.0

    # ---- the script: each `yield` is one tick ---------------------------------

    def _run(self):
        for axis in (0, 1):
            yield from self._measure(axis)
            if self.error:
                return
        self.phase = "move"
        yield from self._go((0.0, 0.0))
        self._cue = self._now
        for i, stroke in enumerate(self.strokes):
            self.phase = "move"
            yield from self._go(stroke[0])
            yield from self._wait(SETTLE)
            if i == 0:
                self.phase = "ready"                 # parked on the first point: time for the shutter
                self._cue = self._now
                while self._now - self._cue < LEAD:
                    self.countdown = LEAD - (self._now - self._cue)
                    yield 0.0, 0.0
                self.countdown = 0.0
            self.phase = "draw"
            self.laser = self.light
            yield from self._wait(LIGHT)
            if len(stroke) == 1:
                yield from self._wait(DOT)
            else:
                for piece in pieces(stroke):
                    yield from self._follow(piece)
            self.laser = False
            self.stroke = i + 1
            yield 0.0, 0.0
        self.seconds = self._now - self._cue
        self.phase = "home"
        yield from self._go((0.0, 0.0))

    def _wait(self, seconds):
        end = self._now + seconds
        while self._now < end:
            yield 0.0, 0.0

    def _measure(self, axis):
        start_time, start = self._now, self.position[axis]
        early = None
        while self._now - start_time < PROBE_SECONDS:
            if early is not None and self._now - early[0] >= 0.5 and abs(self.position[axis] - start) >= PROBE_DEG:
                break                                  # a fast head has moved far enough
            if early is None and self._now - start_time >= PROBE_SKIP:
                early = (self._now, self.position[axis])
            command = [0.0, 0.0]
            command[axis] = self.speed
            yield tuple(command)
        late = (self._now, self.position[axis])
        yield from self._wait(SETTLE + 0.4)
        moved = self.position[axis] - start
        if early is None or abs(moved) < 0.3 or abs(late[1] - early[1]) < 0.1:
            self.error = "The head barely moved while measuring. Raise the drawing speed and try again."
            return
        slope = abs(late[1] - early[1]) / (late[0] - early[0])
        self.rate[axis] = slope / self.speed
        late_by = early[0] - start_time - abs(early[1] - start) / slope     # as if it had started on time
        self._delays.append(max(0.05, min(MAX_DELAY, late_by)))
        self.delay = sum(self._delays) / len(self._delays)
        if moved < 0:
            self._sign[axis] = -1.0
            position = list(self.position)
            position[axis] = -position[axis]
            self.position = tuple(position)

    def _drive(self, vx, vy):
        """Degrees per second -> joystick speeds."""
        x, y = vx / self.rate[0], vy / self.rate[1]
        over = max(1.0, math.hypot(x, y))
        return x / over, y / over

    def _predicted(self):
        """Where the head is by now: the reading is `delay` old."""
        x, y = self.position
        since = self._now - self.delay
        for i, (t, vx, vy) in enumerate(self._sent):
            end = self._sent[i + 1][0] if i + 1 < len(self._sent) else self._now
            held = max(0.0, end - max(t, since))
            x, y = x + vx * held, y + vy * held
        return x, y

    def _go(self, target):
        """Drive to a point with the laser off (also used to close up on the end of a stroke)."""
        top = self.speed * min(self.rate)
        start = self._now
        limit = _dist(self.position, target) / top * 2 + 6.0
        while True:
            here = self._predicted()
            gap = _dist(here, target)
            if gap <= ARRIVED:
                break
            if self._now - start > limit:
                if gap > 1.0:
                    self.error = "The head could not reach a point of the drawing."
                break
            v = min(top, max(0.15 * top, 1.8 * gap))
            yield self._drive((target[0] - here[0]) / gap * v, (target[1] - here[1]) / gap * v)

    def _follow(self, path):
        """Steer along a path by always aiming a little ahead of the nearest point."""
        top = self.speed * min(self.rate)
        lengths = [0.0]
        for a, b in zip(path, path[1:]):
            lengths.append(lengths[-1] + _dist(a, b))
        total = lengths[-1]
        ahead = max(0.3, top * 0.25)
        done = 0.0
        start, limit = self._now, total / top * 2.5 + 6.0

        def at(s):
            for i in range(1, len(path)):
                if lengths[i] >= s:
                    k = (s - lengths[i - 1]) / ((lengths[i] - lengths[i - 1]) or 1.0)
                    return tuple(a + (b - a) * k for a, b in zip(path[i - 1], path[i]))
            return path[-1]

        while True:
            here = self._predicted()
            best = (math.inf, done)
            for i in range(1, len(path)):                  # nearest point, only just ahead: loops close
                a, b = path[i - 1], path[i]
                if lengths[i] < done or lengths[i - 1] > done + 2 * ahead:
                    continue
                dx, dy = b[0] - a[0], b[1] - a[1]
                k = ((here[0] - a[0]) * dx + (here[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1.0)
                k = max(0.0, min(1.0, k))
                s = max(done, lengths[i - 1] + k * (lengths[i] - lengths[i - 1]))
                gap = _dist(here, at(s))
                if gap < best[0]:
                    best = (gap, s)
            done = best[1]
            left = total - done
            if left <= ARRIVED:
                break
            if self._now - start > limit:
                self.error = "The head could not follow the drawing. Lower the drawing speed."
                break
            aim = at(min(total, done + ahead))
            gap = _dist(here, aim) or 1.0
            v = min(top, max(0.35 * top, 2.5 * left))
            yield self._drive((aim[0] - here[0]) / gap * v, (aim[1] - here[1]) / gap * v)
        if _dist(self._predicted(), path[-1]) > ARRIVED:
            yield from self._go(path[-1])

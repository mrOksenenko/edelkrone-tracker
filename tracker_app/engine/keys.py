"""Keypoints for the slider (or the boom of a jib): drive through a list of positions.

Pure logic with no hardware: step(now, position_cm) answers with a joystick speed.
The rig feeds it the position the slider reports and sends the answer.

Safety built in:
  * a stop is always a stop: at the end, when the direction reverses (at least 0.3 s) and at a pause
  * the carriage that does not move, or moves away from the point, ends the run
  * a missing position ends the run
  * the points are the only ends: the run goes between positions the carriage has been at
"""
from __future__ import annotations

from dataclasses import dataclass

MODES = ("once", "loop", "pingpong")
MODE_TITLES = {"once": "Once", "loop": "Loop", "pingpong": "Ping-pong"}

TOLERANCE = 0.4          # cm: close enough to count as "there"
REVERSAL_HOLD = 0.3      # s: standing still before the direction turns round
APPROACH = 0.2           # slowest approach, as a share of the speed
FLOOR = 0.08             # lowest joystick value that still turns the motor
ACCEL_EASED = 0.8        # speed per second when speeding up, slow into every point
ACCEL_PLAIN = 3.0        # the same, "no slowing" mode: a quick but not a violent start
STALL_SECONDS = 3.0      # without moving 0.3 cm in this time the run ends
STALL_DISTANCE = 0.3
WRONG_WAY = 3.0          # cm further away than it has been closest


def sign(x: float) -> int:
    return (x > 0) - (x < 0)


@dataclass
class Plan:
    points: list[float]              # cm, in the order of travel
    mode: str = "once"
    speed: float = 0.3               # joystick fraction, 0..1
    ease: bool = True                # slow down into every point
    slow_cm: float = 8.0             # length of that slowing
    dwell: float = 0.0               # seconds standing still at each point


def problem(plan: Plan, window: tuple[float, float] | None) -> str:
    """Why this plan cannot run, or an empty string."""
    if not plan.points:
        return "Add at least one point."
    if plan.mode not in MODES:
        return "Choose Once, Loop or Ping-pong."
    if plan.mode != "once" and len(plan.points) < 2:
        return "A loop needs at least two points."
    if not 0.0 < plan.speed <= 1.0:
        return "The speed must be between 0 and 1."
    if window is None:                       # no limits beyond the points themselves
        return ""
    lo, hi = window
    for i, p in enumerate(plan.points, 1):
        if not lo <= p <= hi:
            return f"Point {i} ({p:.1f} cm) is outside the rail range {lo:.1f} … {hi:.1f} cm."
    return ""


def describe(plan: Plan, here: float | None = None) -> str:
    """The motion in plain words, for the question that comes before it starts."""
    n = len(plan.points)
    route = " → ".join(f"{p:.1f}" for p in plan.points)
    what = {"once": f"drive once through {n} point{'s' if n > 1 else ''}",
            "loop": f"go round the {n} points again and again, from the last one straight to the first",
            "pingpong": f"go back and forth over the {n} points, again and again"}[plan.mode]
    start = f"It first drives from {here:.1f} cm to the first point. " if here is not None else ""
    how = (f"slows down into every point (over {plan.slow_cm:.0f} cm)" if plan.ease
           else "keeps the same speed up to every point and does not slow down for them")
    stops = "It stops at the ends and wherever the direction turns round"
    stops += (f", and waits {plan.dwell:g} s at every point." if plan.dwell else ".")
    forever = " It runs until you press Stop." if plan.mode != "once" else ""
    return (f"The slider will {what}: {route} cm.\n{start}Speed {plan.speed:.0%}; it {how}. "
            f"{stops}{forever}\n\nIs the whole path clear?")


class Player:
    """Walks the carriage along the plan. Call step() about ten times a second."""

    def __init__(self, plan: Plan):
        self.plan = plan
        self.points = list(plan.points)
        self.n = 0                       # which leg: the target is seq(n)
        self.done = False
        self.finished = False            # reached the end of the route, as opposed to stopped
        self.error = ""
        self.blocked = False             # ended because the carriage could not move
        self.phase = "start"            # start | move | hold | done
        self.cmd = 0.0                   # current speed, 0..1
        self._dir = 0
        self._leg_start = 0.0
        self._best = 1e9                 # closest distance to the target on this leg
        self._until = 0.0
        self._prev_t = None
        self._still_t = None
        self._still_pos = 0.0
        self._first_pos = None

    # ---- the route ---------------------------------------------------------

    def seq(self, n: int):
        """The n-th target, or None when the run is over."""
        p, mode = self.points, self.plan.mode
        if n < 0:
            return None
        if mode == "once":
            return p[n] if n < len(p) else None
        if mode == "loop":
            return p[n % len(p)]
        period = 2 * (len(p) - 1)
        k = n % period
        return p[k if k < len(p) else period - k]

    @property
    def target(self):
        return self.seq(self.n)

    @property
    def index(self) -> int:
        """Which entry of the list is the target now (0-based)."""
        p, mode = self.points, self.plan.mode
        if mode == "loop":
            return self.n % len(p)
        if mode == "pingpong":
            k = self.n % (2 * (len(p) - 1))
            return k if k < len(p) else 2 * (len(p) - 1) - k
        return min(self.n, len(p) - 1)

    # ---- one step ----------------------------------------------------------

    def fail(self, text: str) -> float:
        self.error, self.done, self.phase, self.cmd = text, True, "done", 0.0
        return 0.0

    def finish(self) -> float:
        self.done, self.finished, self.phase, self.cmd = True, True, "done", 0.0
        return 0.0

    def step(self, now: float, pos) -> float:
        """The slide speed to send now: -1..1, positive toward larger cm."""
        if self.done:
            return 0.0
        if pos is None:
            self.blocked = self._first_pos is not None      # lost on the way: it has stopped answering
            return self.fail("The slider position is not known.")
        dt = 0.0 if self._prev_t is None else min(now - self._prev_t, 0.5)
        self._prev_t = now
        if self._first_pos is None:
            self._first_pos = pos
            self._begin_leg(now, pos)
        if self.phase == "hold":
            if now < self._until:
                return 0.0
            self._begin_leg(now, pos)
        if self.done:
            return 0.0
        return self._move(now, pos, dt)

    def _begin_leg(self, now, pos):
        target = self.target
        if target is None:
            self.finish()
            return
        self.phase = "move"
        self._dir = sign(target - pos)
        self._best = abs(target - pos)
        self._still_t, self._still_pos = now, pos

    def _move(self, now, pos, dt) -> float:
        target = self.target
        err = target - pos
        close = abs(err) <= TOLERANCE or (self._dir and err * self._dir <= 0)
        if close:
            return self._arrive(now, pos)
        self._best = min(self._best, abs(err))
        if abs(err) > self._best + WRONG_WAY:
            return self.fail("The slider is moving away from the point. Stopped.")
        if self.cmd > 0.05:
            if abs(pos - self._still_pos) >= STALL_DISTANCE:
                self._still_t, self._still_pos = now, pos
            elif now - self._still_t > STALL_SECONDS:
                self.blocked = True
                return self.fail("The slider does not move: blocked, or at the end of the rail. Stopped.")
        else:
            self._still_t, self._still_pos = now, pos
        want = self.plan.speed
        if self.plan.ease:
            floor = min(want, max(FLOOR, APPROACH * want))
            want = max(floor, want * min(1.0, abs(err) / max(self.plan.slow_cm, 1.0)))
        rate = ACCEL_EASED if self.plan.ease else ACCEL_PLAIN
        self.cmd = want if want <= self.cmd else min(want, self.cmd + rate * dt)
        if self.cmd > 0:                     # below this the motor does not turn, but never above the speed
            self.cmd = max(self.cmd, min(FLOOR, self.plan.speed))
        return self._dir * self.cmd

    def _arrive(self, now, pos) -> float:
        """At the target: carry on through it, or stand still first."""
        here = self.target
        ahead = self.seq(self.n + 1)
        reverses = ahead is not None and self._dir != 0 and sign(ahead - here) not in (0, self._dir)
        straight = ahead is not None and not reverses and ahead != here
        self.n += 1
        if straight and not self.plan.dwell:
            self._begin_leg(now, pos)       # no stop: the speed carries on
            if self.done:
                return 0.0
            return self._dir * self.cmd
        wait = self.plan.dwell
        if reverses or ahead is None:
            wait = max(wait, REVERSAL_HOLD if reverses else 0.0)
        self.cmd = 0.0
        if ahead is None:
            return self.finish()
        self.phase, self._until = "hold", now + wait
        return 0.0

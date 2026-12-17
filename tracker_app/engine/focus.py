"""Where the focus ring has to be for a person at some distance. No hardware here, so it is testable.

The lens is not asked for a distance. Marks are made by hand: the ring is turned until the subject is sharp
and "in focus now" is pressed, which stores the ring position together with what the subject looked like.
Two things serve as that look:

  size  the height of the person in the picture, as a fraction of it. A person twice as far away looks half
        as tall, and a lens focuses about linearly in one over the distance, so ring position is close to a
        straight line in the size near the marks. The ends of the ring are only limits: how the ring turns
        between a mark and the stop at infinity is not known (a lens does not turn as a straight line in one
        over the distance), so the map is made of the marks alone. With one mark the ring stays there.
  lens  where the iPhone's own autofocus has put its lens (0 near .. 1 far), if the phone reports it.
"""
from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass

SOURCES = ("size", "lens")
LEAD_MAX = 8.0          # percent of the ring: the most the target is aimed ahead
SAMPLES = 15          # frames (half a second): the middle one is taken, a person's box jumps about


@dataclass
class Mark:
    percent: float            # ring position, percent of the travel the device learned
    size: float = 0.0         # person height / picture height at the time
    lens: float | None = None
    distance: float | None = None   # metres, when the user knew it: only shown

    def to_dict(self):
        return {"percent": self.percent, "size": self.size, "lens": self.lens, "distance": self.distance}

    @classmethod
    def from_dict(cls, d):
        return cls(float(d["percent"]), float(d.get("size") or 0.0), d.get("lens"), d.get("distance"))


def marks_of(settings) -> list[Mark]:
    out = []
    for d in settings.focus_marks:
        try:
            out.append(Mark.from_dict(d))
        except (KeyError, TypeError, ValueError):
            continue
    return out


DISAGREE = 4.0        # percent of the ring: marks further off the trend than this are called contradicting


def raw_curve(settings, source: str) -> list[tuple[float, float]]:
    """(look, percent) of the marks as made, sorted by look, one per look."""
    pts = {}
    for m in marks_of(settings):
        x = m.size if source == "size" else m.lens
        if x is None or (source == "size" and x <= 0):
            continue
        pts[round(x, 4)] = m.percent
    return sorted(pts.items())


def _trend(pts):
    """+1 if the ring turns up with the look, -1 if down (from a straight line through the marks)."""
    n = len(pts)
    mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    slope = sum((p[0] - mx) * (p[1] - my) for p in pts)
    return 1 if slope >= 0 else -1


def _pooled(pts, sign):
    """The marks made monotone by pooling neighbours that contradict by a little: hand-made marks wobble."""
    blocks = []                                  # [sum of y, count, x of the first]
    for x, y in pts:
        blocks.append([y * sign, 1, x])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            top = blocks.pop()
            blocks[-1][0] += top[0]
            blocks[-1][1] += top[1]
    out = []
    for total, count, x0 in blocks:
        out.append((x0, sign * total / count))
    return out


def curve(settings, source: str) -> list[tuple[float, float]]:
    """(look, percent) pairs along which the ring is moved, sorted by look, monotone.

    Only the marks make it. The end stops are not marks: a line drawn from one mark to the stop at infinity
    (look 0) was far steeper than the marks of the same lens show, and put the ring 10 to 20 % off."""
    pts = raw_curve(settings, source)
    if len(pts) < 2:
        return pts
    return _pooled(pts, _trend(pts))


def problem(settings, source: str) -> str | None:
    """Why the marks cannot be used yet, or None."""
    pts = curve(settings, source)
    if source == "size" and len(pts) == 1:
        return None                                      # one mark: the ring stays at it (see percent_for)
    if len(pts) < 2:
        if source == "size":
            return "Mark one subject in focus (\"The subject is in focus now\"), or better 3 or 4 at different distances."
        return "Mark two subjects in focus at different distances."
    if abs(pts[-1][1] - pts[0][1]) < 0.5:
        return "All the marks have the same ring position."
    raw = raw_curve(settings, source)
    pooled = dict(pts)
    trend = [y for x, y in sorted(pooled.items())]
    worst = 0.0
    for x, y in raw:                                     # how far each mark is from the monotone trend
        ys = max((px, py) for px, py in pts if px <= x)[1] if any(px <= x for px, _ in pts) else trend[0]
        worst = max(worst, abs(y - ys))
    if worst > DISAGREE:
        return ("The marks do not agree: the nearer the subject, the ring should always turn the same way "
                "(delete the odd mark).")
    return None


def percent_for(settings, source: str, x: float) -> float | None:
    """Ring position for a subject that looks like `x`; None while the marks are not enough."""
    if problem(settings, source):
        return None
    pts = curve(settings, source)
    if len(pts) == 1:                                    # one mark: no way to tell how the ring should turn
        lo, hi = limits(settings)
        return max(lo, min(hi, pts[0][1]))
    if x <= pts[0][0]:
        (x0, y0), (x1, y1) = pts[0], pts[1]
    elif x >= pts[-1][0]:
        # beyond the last mark: the steeper of the trend of all the marks and of the last two. A ring turns
        # faster and faster towards infinity (the marks of the Samyang 16 show a slope 2.4 times that of the
        # near ones), so a line through all of them runs short there and the subject goes soft.
        slopes = [(pts[-1][1] - pts[-2][1]) / (pts[-1][0] - pts[-2][0])]
        if len(pts) > 2:
            slopes.append((pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0]))
        y = pts[-1][1] + max(slopes, key=abs) * (x - pts[-1][0])
        lo, hi = limits(settings)
        return max(lo, min(hi, y))
    else:
        i = max(j for j, p in enumerate(pts) if p[0] <= x)
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
    y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    lo, hi = limits(settings)
    return max(lo, min(hi, y))


def limits(settings) -> tuple[float, float]:
    """The ring may not go past the ends the user marked."""
    ends = [v for v in (settings.focus_macro_pct, settings.focus_inf_pct) if v is not None]
    if len(ends) == 2:
        return min(ends), max(ends)
    return 0.0, 100.0


class Follower:
    """From what the subject looks like to a steady ring position to send to the motor."""

    def __init__(self, settings):
        self.s = settings
        self.reset()

    def reset(self):
        self.target = None
        self.last_t = None
        self.rate = 0.0                       # percent per second the (smoothed) target is moving at
        self.looks = deque(maxlen=SAMPLES)

    def update(self, now: float, x: float | None, source: str):
        """Returns the position to send now, or None to leave the ring where it is."""
        s = self.s
        dt = 0.0 if self.last_t is None else min(now - self.last_t, 0.5)
        self.last_t = now
        if x is None:                         # nobody to look at, or cut off by the frame: keep what we had
            self.rate = 0.0
            return None
        self.looks.append(x)
        want = percent_for(s, source, statistics.median(self.looks))
        if want is None:
            return None
        if self.target is None:
            self.target = want
        else:
            alpha = dt / (dt + max(s.focus_smooth, 0.0)) if dt > 0 else 0.0
            step = self.target + (want - self.target) * alpha
            cap = s.focus_max_rate * dt                          # percent per second at most
            move = max(-cap, min(cap, step - self.target))
            self.target += move
            if dt > 0:                                           # the trend, itself smoothed over half a second
                self.rate += (move / dt - self.rate) * (dt / (dt + 0.5))
        lead = max(s.focus_lead, 0.0)
        ahead = self.target + max(-LEAD_MAX, min(LEAD_MAX, self.rate * lead))
        lo, hi = limits(s)
        return max(lo, min(hi, ahead))                           # always: when to send is for the rig to decide

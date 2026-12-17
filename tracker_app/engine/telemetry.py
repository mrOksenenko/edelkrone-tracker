"""Numbers of a tracking session, written to a file, and a report that reads them.

The report says how well the head held the person (offset, calm, lost time) and whether pan and tilt
answer the right way, which is the thing that went wrong on the first try with two HeadONE units.
"""
from __future__ import annotations

import csv
import json
import threading
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np

FOLDER = Path.home() / "Library/Logs/edelkrone Tracker"
FIELDS = ["t", "state", "people", "ex", "ey", "pan", "tilt", "slide", "pan_deg", "tilt_deg", "slide_cm", "fps"]
KEEP = 20            # sessions kept on disk


class Recorder:
    """One CSV file per tracking session. Called from the camera thread; starts and stops from the window."""

    def __init__(self, folder: Path = FOLDER):
        self.folder = folder
        self.lock = threading.Lock()
        self.file = self.writer = None
        self.path: Path | None = None       # the file being written, or the last one written
        self.t0 = 0.0

    @property
    def active(self) -> bool:
        return self.writer is not None

    def start(self, settings=None) -> Path | None:
        with self.lock:
            self._close()
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                self.path = self.folder / time.strftime("tracking-%Y%m%d-%H%M%S.csv")
                self.file = open(self.path, "w", newline="")
                if settings is not None:
                    self.file.write("# " + json.dumps(asdict(settings), default=str) + "\n")
                self.writer = csv.writer(self.file)
                self.writer.writerow(FIELDS)
                self.t0 = time.monotonic()
            except OSError:
                self.file = self.writer = None
                return None
            self._prune()
            return self.path

    def row(self, state, people, err, command, pose, fps):
        """err: (ex, ey); command: (pan, tilt, slide); pose: (pan_deg, tilt_deg, slide_cm) or None."""
        with self.lock:
            if self.writer is None:
                return
            pose = pose or (None, None, None)
            values = [round(time.monotonic() - self.t0, 3), state, people, *err, *command, *pose, round(fps, 1)]
            self.writer.writerow(["" if v is None else (round(v, 4) if isinstance(v, float) else v) for v in values])

    def stop(self) -> Path | None:
        with self.lock:
            self._close()
            return self.path

    def _close(self):
        if self.file is not None:
            try:
                self.file.close()
            except OSError:
                pass
        self.file = self.writer = None

    def _prune(self):
        for old in sorted(self.folder.glob("tracking-*.csv"))[:-KEEP]:
            try:
                old.unlink()
            except OSError:
                pass


def load(path: Path) -> dict[str, np.ndarray]:
    """Columns of a session file; numbers as floats (nan where empty), states as text."""
    with open(path, newline="") as f:
        lines = [line for line in f if not line.startswith("#")]
    rows = list(csv.DictReader(lines))
    out = {}
    for name in FIELDS:
        raw = [r.get(name, "") for r in rows]
        if name == "state":
            out[name] = np.array(raw)
        else:
            out[name] = np.array([float(v) if v not in ("", None) else np.nan for v in raw])
    return out


def _corr(a, b) -> float | None:
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 20 or a[ok].std() < 1e-6 or b[ok].std() < 1e-6:
        return None
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def axes_check(d: dict, lag: float = 0.4) -> dict:
    """Does the head turn the way the tracker wants? Correlates what the tracker wanted (pan + = towards the
    right of the picture, tilt + = up, before the Invert switches) with how the offset changed `lag`
    seconds later. With the right wiring turning right makes the offset smaller (the correlation is
    negative), and turning up makes it bigger (positive)."""
    t = d["t"]
    if len(t) < 30:
        return {}
    steps = max(1, int(round(lag / max(np.median(np.diff(t)), 1e-3))))
    tracking = d["state"] == "tracking"
    ex, ey = d["ex"], d["ey"]
    dex = np.full_like(ex, np.nan)
    dey = np.full_like(ey, np.nan)
    dex[:-steps] = ex[steps:] - ex[:-steps]
    dey[:-steps] = ey[steps:] - ey[:-steps]
    keep = tracking & np.roll(tracking, -steps)
    pan, tilt = np.where(keep, d["pan"], np.nan), np.where(keep, d["tilt"], np.nan)
    return {"pan_on_x": _corr(pan, dex), "pan_on_y": _corr(pan, dey),
            "tilt_on_y": _corr(tilt, dey), "tilt_on_x": _corr(tilt, dex)}


def header(path: Path) -> dict:
    """The settings the session started with."""
    try:
        with open(path) as f:
            first = f.readline()
        return json.loads(first[2:]) if first.startswith("# ") else {}
    except (OSError, ValueError):
        return {}


def verdict(check: dict, swapped_now: bool = False) -> list[str]:
    """Plain sentences about the axes."""
    lines = []
    px, py, ty, tx = (check.get(k) for k in ("pan_on_x", "pan_on_y", "tilt_on_y", "tilt_on_x"))
    if px is None and ty is None:
        return ["Too little movement to judge the directions: track a person who walks around."]
    pan_crossed = px is not None and py is not None and abs(py) > 0.5 and abs(py) > abs(px) + 0.3
    tilt_crossed = ty is not None and tx is not None and abs(tx) > 0.5 and abs(tx) > abs(ty) + 0.3
    if pan_crossed or tilt_crossed:
        lines.append("Pan and tilt look swapped: switch “Swap pan and tilt” in Manual control "
                     f"(it was {'on' if swapped_now else 'off'} for this session).")
    else:
        if px is not None:
            lines.append("Pan turns the right way." if px < -0.15 else
                         "Pan turns the WRONG way: switch “Invert pan”." if px > 0.3 else
                         "Pan does not clearly answer (the person was still, or the head is slow).")
        if ty is not None:
            lines.append("Tilt turns the right way." if ty > 0.15 else
                         "Tilt turns the WRONG way: switch “Invert tilt”." if ty < -0.3 else
                         "Tilt does not clearly answer (little up and down movement).")
    return lines


def analyze(path: Path) -> dict:
    d = load(path)
    t = d["t"]
    if len(t) < 5:
        return {"seconds": float(t[-1]) if len(t) else 0.0, "samples": len(t)}
    dt = np.diff(t)
    tracking = d["state"] == "tracking"
    seconds = float(t[-1] - t[0])
    share = {k: float(np.sum(dt[d["state"][:-1] == k]) / max(seconds, 1e-6)) for k in set(d["state"])}
    ex, ey = d["ex"][tracking], d["ey"][tracking]
    pan, tilt = d["pan"], d["tilt"]
    jerk = float(np.sqrt(np.nanmean(np.square(np.diff(pan) / np.maximum(dt, 1e-3))))) if len(pan) > 2 else 0.0
    flips = int(np.sum((np.sign(ex[1:]) * np.sign(ex[:-1]) < 0) & (np.abs(ex[1:]) > 0.08))) if len(ex) > 2 else 0
    return {
        "seconds": seconds, "samples": len(t), "share": share,
        "fps": float(np.nanmedian(d["fps"])) if len(d["fps"]) else 0.0,
        "rms_x": float(np.sqrt(np.mean(ex ** 2))) if len(ex) else None,
        "rms_y": float(np.sqrt(np.mean(ey ** 2))) if len(ey) else None,
        "mean_x": float(np.mean(ex)) if len(ex) else None,
        "mean_y": float(np.mean(ey)) if len(ey) else None,
        "within_5": float(np.mean((np.abs(ex) < 0.05) & (np.abs(ey) < 0.05))) if len(ex) else None,
        "jerk": jerk, "overshoots": flips,
        "check": axes_check(d),
    }


def head_response(d: dict, step: float = 0.2) -> dict | None:
    """How the head answers a command: the delay, the lag and the speed at full command (deg/s).

    Fits the head's turning speed (from its reported pose) to the commands that were sent: a delay, then a
    first-order lag. The pose comes in about every 0.3 s, so this is rough: good to 0.1 s and 10 %.
    Returns None when the session has too little movement to tell."""
    t = d["t"]
    if len(t) < 100 or t[-1] - t[0] < 20:
        return None
    grid = np.arange(t[0], t[-1], step)
    get = lambda k: np.interp(grid, t, np.nan_to_num(d[k]))
    cmd, pose = {"pan": get("pan"), "tilt": get("tilt")}, {"pan": get("pan_deg"), "tilt": get("tilt_deg")}
    speed = {k: np.convolve(np.gradient(pose[k], step), np.ones(5) / 5, "same") for k in pose}

    def shaped(c, delay, lag):
        a, shift, s, out = step / (step + lag), int(round(delay / step)), 0.0, np.zeros(len(c))
        for i in range(len(c)):
            s += ((c[i - shift] if i >= shift else 0.0) - s) * a
            out[i] = s
        return out

    moved = {k: float(np.ptp(pose[k])) for k in pose}
    if max(moved.values()) < 8.0 or max(float(np.abs(c).mean()) for c in cmd.values()) < 0.05:
        return None
    lead = max(moved, key=moved.get)               # the axis that moved most tells the delay and the lag
    best = None
    for delay in np.arange(0.0, 1.21, step):
        for lag in (0.05, 0.2, 0.4, 0.6, 0.9, 1.2):
            y = shaped(cmd[lead], delay, lag)
            gain = float(y @ speed[lead] / max(y @ y, 1e-9))
            err = float(np.sum((speed[lead] - gain * y) ** 2))
            if best is None or err < best[0]:
                best = (err, delay, lag)
    _, delay, lag = best
    out = {"delay": float(delay), "lag": float(lag)}
    for k in ("pan", "tilt"):
        y = shaped(cmd[k], delay, lag)
        if moved[k] >= 8.0 and y @ y > 1e-6:
            out[k] = abs(float(y @ speed[k] / (y @ y)))
    return out


def report(path: Path) -> str:
    r = analyze(path)
    if "share" not in r:
        return f"{path.name}: too short to say anything ({r['seconds']:.0f} s)."
    names = {"tracking": "following", "following": "turning after a loss", "searching": "searching",
             "lost": "lost", "idle": "idle"}
    parts = ", ".join(f"{names.get(k, k)} {v:.0%}" for k, v in sorted(r["share"].items(), key=lambda kv: -kv[1]))
    lines = [f"Session {path.name}", f"{r['seconds']:.0f} s at {r['fps']:.0f} fps: {parts}."]
    if r["rms_x"] is not None:
        lines += [
            f"Offset from the target spot while following (in half pictures: 0.10 = 5 % of the width): "
            f"across {r['rms_x']:.2f} typical, {r['mean_x']:+.2f} on average; up/down {r['rms_y']:.2f}, "
            f"{r['mean_y']:+.2f}.",
            f"Within 5 % of the spot: {r['within_5']:.0%} of the time.",
            f"Crossed the spot {r['overshoots']} times (many = overshoot or hunting). "
            f"Pan command change {r['jerk']:.1f} per second (lower = smoother).",
        ]
        if abs(r["mean_x"]) > 0.08:
            lines.append("A steady offset to one side: raise “Lag fix” or lower the dead zone.")
    head = head_response(load(path))
    if head:
        dps = " and ".join(f"{head[k]:.0f} deg/s ({k})" for k in ("pan", "tilt") if k in head)
        lines.append(f"The head answers after about {head['delay']:.1f} s and takes {head['lag']:.1f} s to get up to speed; "
                     f"it turns {dps} at full command. “Learn the head” puts these into the head model.")
    lines += ["", *verdict(r["check"], bool(header(path).get("swap_axes"))),
              "(The directions are a hint from the numbers, not a proof: check them with the manual sticks.)"]
    return "\n".join(lines)


def latest(folder: Path = FOLDER) -> Path | None:
    files = sorted(folder.glob("tracking-*.csv"))
    return files[-1] if files else None

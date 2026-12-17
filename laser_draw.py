"""Laser writing on its own, without the Tracker window. MOVES the HeadPLUS and lights its laser.

  laser_draw.py check                      can the head turn with the laser on, and go dark between strokes?
  laser_draw.py write A --rehearse         the same motion with the laser off, to measure the time
  laser_draw.py write A --height 30 --distance 2
  laser_draw.py write HELLO --width 150 --distance 3
  laser_draw.py ask                        type the text, the distance and the size by hand

The distance is measured by you: the head does not tell what its laser measures.

Run it in Terminal (laser_draw.command): macOS kills Bluetooth use from inside an assistant app.
Stop: Ctrl+C or the stop button on the head. The laser is switched off on the way out.
The laser command is internal to the SDK and not officially supported. Close the Tracker app first.
"""
from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tracker_app"))

from engine import draw                 # noqa: E402
from engine.rig import Rig              # noqa: E402
from engine.settings import Settings    # noqa: E402

HEAD_MAC = "4C:11:AE:7A:68:94"
TRACE = ROOT / "laser_draw_trace.txt"   # what was planned and where the head really went (JSON)


def announce(words: str) -> None:
    """Said aloud: whoever presses the shutter is at the camera, not at the screen."""
    with suppress(OSError):
        subprocess.Popen(["say", words])


def head_state(rig) -> str:
    """What the head says it is doing, e.g. TARGET_LEARNING_LASER_ON."""
    try:
        rig.device.refresh()
        return rig.device.point._session.state.general_status.state.name
    except Exception:
        return "?"


def position(rig):
    pose = rig._pose()
    return pose.pan_deg, pose.tilt_deg


# ---- check -------------------------------------------------------------------

CHECK = (  # label, seconds, pan, tilt, laser
    ("1. laser on, standing still", 2.0, 0.0, 0.0, True),
    ("2. turning right, laser on", 2.0, 1.0, 0.0, True),
    ("3. stopped, laser should still be on", 2.0, 0.0, 0.0, True),
    ("4. laser off", 2.0, 0.0, 0.0, False),
    ("5. turning back left, laser off", 2.0, -1.0, 0.0, False),
    ("6. laser on again", 1.5, 0.0, 0.0, True),
    ("7. turning up, laser on", 1.5, 0.0, 1.0, True),
    ("8. laser off", 1.0, 0.0, 0.0, False),
    ("9. turning back down, laser off", 1.5, 0.0, -1.0, False),
)


def check(rig, speed: float) -> None:
    signs = (-1 if rig.s.invert_pan else 1, -1 if rig.s.invert_tilt else 1)
    lit = False
    results = []
    try:
        for label, seconds, pan, tilt, laser in CHECK:
            print(label, flush=True)
            if laser != lit:
                rig._learn("LASER_ON" if laser else "ABORT")
                lit = laser
            start, states = position(rig), []
            end, told = time.monotonic() + seconds, 0.0
            while time.monotonic() < end:
                axes = {name: value * speed * sign
                        for name, value, sign in zip(("pan", "tilt"), (pan, tilt), signs) if value}
                rig._send(axes)
                if time.monotonic() - told >= 0.5:
                    told = time.monotonic()
                    states.append(head_state(rig))
                    print(f"     {states[-1]:28s} pan {position(rig)[0]}  tilt {position(rig)[1]}", flush=True)
                time.sleep(0.1)
            rig._send({})
            time.sleep(0.5)
            now = position(rig)
            states.append(head_state(rig))
            moved = [round(b - a, 2) if a is not None and b is not None else None for a, b in zip(start, now)]
            results.append({"step": label, "moved_pan_tilt": moved, "states": states})
            print(f"     moved pan {moved[0]}, tilt {moved[1]}; now {states[-1]}", flush=True)
    finally:
        if lit:
            rig._learn("ABORT")
        TRACE.write_text(json.dumps({"mode": "check", "speed": speed, "steps": results}, indent=1))
    print("\nWhat did you see on the wall? A line right, dark on the way back, a line up?")


# ---- write -------------------------------------------------------------------

def last_rate() -> float:
    with suppress(OSError, ValueError):
        return float(json.loads(TRACE.with_name("laser_draw_rate.txt").read_text()))
    return 0.0


def write(rig, args) -> None:
    strokes, (wide, high) = draw.plan(args.text, args.height, args.distance)
    seconds = draw.estimate(strokes, args.speed, last_rate())
    shutter, bulb = draw.shutter(seconds)
    print(f"“{args.text}”: {wide:.0f} × {high:.0f} cm on the wall. Expect about {seconds:.0f} s, "
          f"so set {'Bulb' if bulb else f'{shutter} s'}{' (guess: not measured yet)' if not last_rate() else ''}.")
    traced, result = [], {}
    previous = [""]

    def emit(kind, data=None):
        if kind == "error":
            print("ERROR:", data, flush=True)
        elif kind == "draw":
            phase = data["phase"]
            if phase == "draw":
                if previous[0] != "draw":
                    traced.append([])
                    print(f"stroke {len(traced)} of {len(strokes)}", flush=True)
                traced[-1].append(data["position"])
            elif phase == "ready" and previous[0] != "ready":
                print(f"\a\n>>> OPEN THE SHUTTER NOW: writing starts in {draw.LEAD:.0f} s <<<\n", flush=True)
                announce("Open the shutter")
            elif data["seconds"] is not None and previous[0] == "draw":
                print(f"\a\n>>> Done: the shutter can close. It took {data['seconds']:.1f} s. <<<\n", flush=True)
                announce("Done. Close the shutter")
            previous[0] = phase
        elif kind == "draw_done":
            result.update(data)

    rig.emit = emit
    try:
        if not rig.draw(draw.Plot(strokes, args.speed, light=not args.rehearse)):
            return
        while rig.drawing:
            rig.drive(time.monotonic())
            time.sleep(0.1)
    finally:
        rig.cancel_draw()
        rig._end_plot()
        TRACE.write_text(json.dumps({"mode": "rehearse" if args.rehearse else "write", "text": args.text,
                                     "planned": strokes, "traced": traced, "result": result}))
        if result.get("rate"):
            TRACE.with_name("laser_draw_rate.txt").write_text(json.dumps(result["rate"]))
    if result.get("seconds") is not None:
        shutter, bulb = draw.shutter(result["seconds"])
        print(f"Measured: {result['seconds']:.1f} s, head {result['rate']:.0f} deg/s at full stick. "
              f"Exposure for this drawing: {'Bulb, about ' if bulb else ''}{shutter} s.")


def number(prompt: str, default: float | None = None) -> float | None:
    """A number above zero typed by hand; Enter gives the default."""
    while True:
        raw = input(prompt).strip().replace(",", ".")
        if not raw:
            return default
        with suppress(ValueError):
            if float(raw) > 0:
                return float(raw)
        print("A number above zero, please.")


def ask(args) -> None:
    """Fills text, distance and size from the keyboard and waits for a go."""
    while True:
        args.text = input("What to write [A]: ").strip() or "A"
        args.distance = number("Distance from the head to the wall, m [2]: ", 2.0)
        args.height = number("Letter height, cm (Enter to give the width of the whole drawing instead): ")
        args.width = None
        if args.height is None:
            args.width = number("Width of the whole drawing, cm [100]: ", 100.0)
        try:
            size(args)
        except ValueError as e:
            print(e)
            continue
        break
    args.rehearse = input("Rehearse with the laser off first? [Y/n]: ").strip().lower() != "n"
    input("Aim the head at the middle of the drawing, then press Enter: the head will move. ")


def size(args) -> tuple[float, float]:
    """Settles the letter height and returns (width, height) on the wall, cm. Raises ValueError."""
    if args.width:
        args.height = draw.height_for_width(args.text, args.width)
    return draw.plan(args.text, args.height, args.distance)[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("check", "write", "ask"))
    parser.add_argument("text", nargs="?", default="A")
    parser.add_argument("--height", type=float, default=30.0, help="letter height on the wall, cm")
    parser.add_argument("--width", type=float, help="width of the whole drawing, cm (instead of --height)")
    parser.add_argument("--distance", type=float, default=2.0, help="head to wall, m")
    parser.add_argument("--speed", type=float, default=0.1, help="joystick fraction, 0.04..0.3")
    parser.add_argument("--delay", type=float, default=3.0, help="seconds before the head starts to move")
    parser.add_argument("--rehearse", action="store_true", help="laser off")
    args = parser.parse_args()
    args.speed = max(0.04, min(0.3, args.speed))
    if args.mode == "ask":
        ask(args)
        args.mode = "write"
    if args.mode == "write":
        try:
            size(args)                   # a wrong size is said before anything connects
        except ValueError as e:
            raise SystemExit(str(e))

    def interrupt(*_):                   # a closed Terminal window must also switch the laser off
        raise KeyboardInterrupt

    signal.signal(signal.SIGHUP, interrupt)
    signal.signal(signal.SIGTERM, interrupt)

    rig = Rig(Settings.load(), emit=lambda kind, data=None: kind == "error" and print("ERROR:", data))
    try:
        print("Connecting to the HeadPLUS…", flush=True)
        rig._connect(HEAD_MAC, [])
        if not {"pan", "tilt"} <= rig.axes or not rig._has_laser():
            raise SystemExit("This device has no pan and tilt with a laser.")
        print(f"Starting in {args.delay:.0f} s. Ctrl+C stops.", flush=True)
        if args.delay > 5:
            announce(f"Head connected. Starting in {args.delay:.0f} seconds")
        time.sleep(args.delay)
        check(rig, args.speed) if args.mode == "check" else write(rig, args)
    finally:
        rig._quit()                      # laser off, motors stopped, disconnected


if __name__ == "__main__":
    main()

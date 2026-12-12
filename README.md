# edelkrone Tracker

A macOS app that keeps a person in frame with edelkrone motion gear. The camera sits on the head,
the Mac finds the person or face in its picture, and the head (and optionally the slider) follows.

Used with: HeadPLUS V1 (with focus motor), Motor Module V2 slider, iPhone or Sony a6300 as the camera.

## Layout

| Path | What it is |
| --- | --- |
| `tracker_app/` | The app: window, tracking, rig control, tests, packaging |
| `*.py`, `*.command` in the root | Earlier terminal prototypes and hardware probes |

## Build

Needs macOS and Python 3.13. `build.sh` expects the virtual environment at `~/edelkrone-env`.

```bash
python3 -m venv ~/edelkrone-env
~/edelkrone-env/bin/pip install -r requirements.txt
tracker_app/build.sh
```

The app appears in `tracker_app/dist/edelkrone Tracker.app`. It is ad-hoc signed, so macOS asks for
camera and Bluetooth access again after each rebuild.

Tests use a stand-in rig and touch no hardware:

```bash
~/edelkrone-env/bin/python tracker_app/tests/test_engine.py
```

## Safety

- The app moves real hardware. Keep the motion path clear; **Space** or **Esc** stops.
- The slider cannot tell where the rail ends. Mark both ends again after the module has been switched off.
- The laser button uses an internal SDK command that is not officially supported.
- The root scripts move devices as soon as they run. Read a script before starting it.

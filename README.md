# edelkrone Tracker

A macOS app that keeps a person in frame with edelkrone motion gear. The camera sits on the head,
the Mac finds the person or face in its picture, and the head (and optionally the slider) follows.

Used with: HeadPLUS V1 (with focus motor), Motor Module V2 slider, iPhone or Sony a6300 as the camera.

## Layout

| Path | What it is |
| --- | --- |
| `tracker_app/` | The app: window, tracking, rig control, tests, packaging |
| `*.py`, `*.command` in the root | Earlier terminal prototypes and hardware probes |

## Writing with the laser

The **Draw** tab turns a letter or a word into a path for the head, so that the range laser writes it
on a wall while a second camera, on a tripod, takes a long exposure. It needs a device with a laser
(HeadPLUS). Aim at the middle of the writing, enter the letter height and the distance to the wall,
run **Rehearse** once (laser off) to measure the time, set the shown exposure, then **Draw with laser**
and open the shutter when the app says so.

## Keypoints for the slider or the boom

On the **Slider** tab, record positions with **Add current position** (or type them), then **Play**:
once, in a loop, or back and forth. Pick the speed, whether it slows down into every point (and over how
many cm) or keeps its speed and passes the middle points, and an optional wait at each point. Head
tracking keeps running during the run, so the carriage travels and the head holds the face. It always
stops at the ends and where the direction turns round, and stops if the carriage is blocked or the
position is lost. Only the slide axis is driven: a JibONE boom counts, the JibPLUS arm axes do not.

## Safety zone

The **Safety** tab draws the part of the phone's picture that the real camera records, as a rectangle
over the preview. Pick the camera (sensor size) and the lens (focal length, adapter factor): the app
shows the angle of view, crop factor and full-frame equivalent. The phone's own angle comes from its
model id (macOS does not report it for a phone used as a camera), or you can type it. Shift the zone
to correct for the camera sitting beside the phone.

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

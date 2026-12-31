# edelkrone Tracker

[Русская версия](README.ru.md)

A macOS app that keeps a person in frame with edelkrone motion gear. The camera sits on the head, the Mac
finds the person, face or chosen object in its picture, and the head follows. A slider can be driven by hand
or between two points while the head goes on following.

**Equipment.** The app drives pan and tilt of an edelkrone head (HeadPLUS, HeadONE, Pan PRO), a slider (or the
boom of a JibONE V1 or V2) and a Focus/Zoom module. Jib arms with their own pan and tilt (JibPLUS, JibONE V3 and
V4) and dollies are not moved yet: the app says so when one is connected. Tried on real equipment: HeadONE, HeadPLUS V1 with
focus motor and Motor Module V2; other models follow the same edelkrone SDK but have not been tried.
Any camera and lens: you add your own.

## Download and install

Needs a Mac with Apple Silicon (M1 or newer) and **macOS 26 or later**.

1. Download the zip from [the latest release](https://github.com/mrOksenenko/edelkrone-tracker/releases/latest) and unzip it.
2. Move **edelkrone Tracker** to Applications and open it. The app is not signed with an Apple certificate, so
   macOS blocks it the first time: go to System Settings → Privacy & Security and press **Open Anyway**.
3. Allow camera and Bluetooth access when macOS asks.

## What the app does

| Tab / place | Functions |
| --- | --- |
| Main page | Preview, framing (keys 1, 2, 3: left third, centre, right third), manual pan and tilt sticks, hold buttons for the slider, **Start tracking** (T), **Stop** (Space or Esc) |
| Devices | Scan and connect the head and modules; choose and connect the camera |
| Tracking | What to follow (whole person, face, object), point on the body to hold, position in the frame, search when the subject is lost, tracking data, report, head learning |
| Motion | Presets (Smooth, Normal, Fast), response and smoothness, head model, handheld look, travel limits, numeric follow |
| Slider | Move the carriage, points A and B, a run once or in a loop, speed, slowing, wait |
| Focus | Lenses, focus wheel, calibration of a lens, focus that follows the person |
| Safety | The part of the phone's picture that the shooting camera records; cameras and lenses |

## Basic use

1. Switch the equipment on and close the edelkrone app on the phone.
2. **Devices**: **Scan**, tick the units that work together, **Connect**. Choose the camera, **Connect camera**.
3. Aim with the sticks. Check that right turns right and up goes up; invert or swap them if not.
4. Pick what to follow and where in the frame to hold it, then **Start tracking**. With several people,
   right-click (two fingers) the one to follow.
5. **Space** or **Esc** stops everything.

## Layout

| Path | What it is |
| --- | --- |
| `tracker_app/` | The app: window, tracking, rig control, tests, packaging |

## The laser

The laser and the **Draw** tab (writing on a wall) are put away for now (`LASER_SHOWN` in `app.py`).

## The slider: points A and B

On the **Slider** tab, drive the carriage with the hold buttons (or push it by hand), press **Set here**
for point A, move, and set point B. **Go to it** drives to one point; **Play** runs A → B once or A ↔ B
in a loop, with a chosen speed, optional slowing into the points and a wait at each. Head tracking keeps
running meanwhile.

There are no rail ends to mark: the points are the working stretch, and the hold buttons have no limits.
If the carriage is pushed for 3 s without moving (or a run loses the position), the app says to reconnect
the equipment and leaves the slider alone until then. The points are forgotten when the equipment is
disconnected or the app is closed. Moving by hand works only if the module reports it; if point B comes
out the same as A, the app says so.

The slider following the subject's distance is put away for now (`FOLLOW_SHOWN` in `app.py`).

## Following an object

Under *What to follow* (main page) choose **Object**, then drag a box round the thing in the picture (a ball,
a bag, a product, a car). The app keeps to what is inside the box with Apple's Vision tracker, which needs no
model and knows no names; when it loses the thing it says "nobody" and the box has to be drawn again. The head
holds the middle of the box, and the slider and the focus ring use the box's height as the size, like a person's.
Two trackers: *Apple Vision* (nothing to install) and *ViT* (OpenCV's TrackerVit: copes better when the object
turns or changes size). ViT needs the model file `tracker_app/models/object_tracking_vittrack_2023sep.onnx` (from the
OpenCV Zoo, `models/object_tracking_vittrack`); the build puts it into the app. Without the file the app says so
and uses Apple Vision.
A focus map made with a person does not fit an object: mark the points again with the object in the picture.

## Handheld look

*Motion* tab → *Handheld look*: while tracking is on, a slow uneven sway is added to pan and tilt, as if the camera
were held in the hands (*Amount* in degrees, *Speed* in Hz). The head answers late and softly, so only a slow sway
comes through (above about 1 Hz little is left), and it has no roll. Add a fast tremble in the edit.

## Safety zone

The **Safety** tab draws the part of the phone's picture that the real camera records, as a rectangle
over the preview. Under **Camera** there are two drop-down lists, one for the camera and one for the lens,
each with *Add* and *Delete*. A camera is a name and a sensor (Micro 4/3, Super 35, APS-C, Full frame or
your own size); a lens is a name and the focal length written on it (and an adapter factor, 1 if there is
none, 0.71 for a Speed Booster). From them the app shows the angle of view, crop factor and full-frame
equivalent. The lists start empty: add your camera and your lenses; they are kept on your Mac
between runs. The phone's own angle comes from its model id (macOS does not report it for a phone used as
a camera), or you can type it. Shift the zone to correct for the camera sitting beside the phone.

## Tracking quality

- **Frame inside the zone** (Safety tab): "position in frame", the framing buttons, the crosshair and the
  grid of thirds refer to what the shooting camera records, not to the whole phone picture.
- **Smooth and sure** (Motion tab): *Look ahead* aims where a person who speeds up or slows down will be,
  to make up for the delay of the picture; *Lag fix* takes out the steady offset behind a walker;
  *Acceleration limit* gives even starts and stops; *Space in front of a walker* holds the person a
  little behind their direction of travel. *Cinematic* sets a gentle combination, *Plain* resets it.
  In a simulation with 0.2 s of delay a walker's steady offset fell from 0.16 to about 0.05 of half the
  picture; real heads still need trying.
- **Head model** (Motion tab): the head answers about half a second late and gets up to speed softly, so a
  tracker that steers by the picture alone always goes on too long and then has to come back. The tracker
  now remembers every command it sent, works out how much turning is still on its way (from the head's
  delay, lag and speed in deg/s) and steers by what is left. It also takes on the speed of a walker at once
  instead of waiting for an offset to build up, and when the person leaves the picture the head goes on
  along the path it was taking, slowing down. Tilt is calmer than pan (a walker bobs up and down).
  The model's numbers can be learned from a recorded session: Tracking tab → *Learn the head from the last
  session* (measured on a HeadPLUS: about 13 deg/s at full command, 0.5 s delay, 0.5 s lag). With the model
  on, smoothing is limited to 0.3 s; Damping and Look ahead only matter with the model off.
  In a simulation with these numbers the typical offset fell by a quarter and the run past the spot after a
  stop by about half; a real head still needs trying, first at a low top speed.
- The speed of the offset is filtered, so a box that shakes is not taken for a moving person, and the
  person being followed is chosen by where it should be by now and by its size, so two people crossing
  do not swap the target.
- **Tracking data** (Tracking tab): every tracking session is written to
  `~/Library/Logs/edelkrone Tracker/tracking-*.csv`; *Report on the last session* gives the typical
  offset, how calm the head was and a hint whether pan and tilt turn the right way.

## Numeric follow (experimental)

With the stick, the head stops for about half a second at every focus move: stick and focus are two different kinds
of command to the firmware. Switch on *Numeric follow* (Motion tab) and the tracker sends **absolute targets** to
the head, the slider and the focus instead: a target runs ahead of the head at the speed the tracker asks for (never
further than *Target may run ahead*), and the firmware plans the way to it. Measured on a HeadPLUS V1: with targets
every 0.2 s along a 6 deg/s wave, 1 % focus steps every 0.5 s made no difference to the head's speed. The head
answers a target about 0.7 s late, so its delay and lag have their own sliders (and *Learn the head* writes into
them while the switch is on). The slider speed in cm/s is an assumption (*Slider speed at full command*), not tried.
The manual sticks and the keypoints still use the stick.

## Focus follows the person

The focus motor (HeadPLUS with a focus motor) can turn the ring by itself as a tracked person comes closer or
goes away. The SDK gives no distance, and the laser measures one point and cannot be read, so the ring is
steered by what the person *looks like*. On the **Focus** tab:

1. *Lens*: the lens on the motor. A lens added here or on the Safety tab appears in both. Every lens keeps its
   own calibration (the ends of the ring and the points below) in the settings file, so choosing a lens
   is enough; nothing is learned again. Deleting a lens deletes its calibration; *Delete the calibration* keeps
   the lens and forgets what was learned.
2. *Focus ring*: a wheel instead of two buttons. Press it and turn it with the pointer round its centre: the
   further the pointer goes round, the more the ring turns (a full turn is 20 % of the ring; Shift makes it
   five times finer). By default the wheel stops at the macro and
   infinity of the lens; *The wheel may go past the calibrated ends* lets it go over the whole travel of
   the motor. *The subject is in focus now* sits right below it.
3. *Calibration of this lens*: done once per lens. (1) *Learn the ring*: the motor turns the ring against both
   stops (10 to 25 s, percent 0 to 100 of the travel); it sweeps again every time you press it, also when the unit
   already knows a lens. (2) Put the ring at the closest focus and press *This is macro*, or at infinity and press
   *This is infinity*: the other end is then the opposite stop, and the bar under the wheel shows both ends at
   once. Marking the second end where it really is replaces the guess. The ring is never sent past the ends;
   they are limits only, not marks: a line from one mark to the stop at infinity was far steeper than the marks of
   the same lens show. (3) The points: with a person in the
   picture (the whole body), turn the wheel until they are sharp and press *The subject is in focus now*;
   step back and do it again, 3 or 4 times at different distances. The ring position and the person's size are
   stored (the distance in metres is optional, shown only); the more points, the more exactly the ring lands
   (the card says rough, good or precise). *Recalibrate this lens* (Lens card) deletes the ends and the points
   and starts with a new sweep.
   The triangle on the bar under the wheel can be pulled too: press or drag on the bar and the ring runs to that
   place (a hollow triangle shows where it is going). The motor takes no speed from the SDK, so the app sets it
   by sending intermediate targets: *Speed of the ring when the marker on the bar is moved* (5 to 100 % of the ring
   per second, 30 by default). The bar stays inside the calibrated ends unless the wheel is let go past them.
4. *Focus follows the person*: switch it on. Targets are
   smoothed, limited to 40 % of the ring per second, and changes below the dead band are not sent. A person
   cut off by the frame, or nobody in the picture, leaves the ring where it is. It works while tracking is on
   (**Start tracking**); **Stop** ends it. The Focus tab says in words what it is doing, and the log has
   `focus follow:` lines.

   *Why the head does not jerk.* On the unit tried, the head slows down while the focus motor is being moved
   (about half a second, seen in the recordings), and the focus command also takes the Bluetooth link for
   0.1 s. So the app (a) writes to the focus motor from a thread of its own, (b) aims the ring *ahead*
   (*Aim ahead*, along the trend of the person's size), (c) moves it only when the tracker's own forecast shows
   the head about to be still, and (d) closes a gap of 3 % or more at least every 3 s even if it never is.
   The ring position is not read while tracking.

**What is kept, and where.** Each lens's ends and points are in
`~/Library/Application Support/edelkrone Tracker/settings.json`, outside the app, so replacing the app keeps them.
*Learn the ring* is about the motor, not the lens: the head remembers the stops until it is switched off. After
restarting or replacing the app with the head still on, **Connect** is enough: the app asks the head (the motor does
not move) and uses what it kept, if the chosen lens is the one last swept. After switching the head off, or for another
lens, press *Learn the ring* again. A lens swapped on the motor without choosing it in the list is not noticed.

Ring position is close to a straight line in the person's size (the size is one over the distance) near the
marks. With one mark the ring stays there; two make a line; more bend it. The map is made of the marks alone. The phone's own focus is no longer used as a source: it reports
nothing on a Continuity Camera. Not yet tried on a real motor with the wheel: start with the switch off,
turn the wheel, then follow.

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
- The slider cannot tell where the rail ends and the hold buttons have no limits: watch the carriage.

## Author

Kirill Oksenenko. Questions and feedback: [Issues](https://github.com/mrOksenenko/edelkrone-tracker/issues).

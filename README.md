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

## Tracking quality

- **Frame inside the zone** (Safety tab): "position in frame", the framing buttons, the crosshair and the
  grid of thirds refer to what the shooting camera records, not to the whole phone picture.
- **Smooth and sure** (Motion tab): *Look ahead* aims where a person who speeds up or slows down will be,
  to make up for the delay of the picture; *Lag fix* takes out the steady offset behind a walker;
  *Acceleration limit* gives even starts and stops; *Space in front of a walker* holds the person a
  little behind their direction of travel. *Cinematic* sets a gentle combination, *Plain* resets it.
  In a simulation with 0.2 s of delay a walker's steady offset fell from 0.16 to about 0.05 of half the
  picture; real heads still need trying.
- **Slider in tracking** (main page, shown while a slider or boom is connected): *Follows the person* keeps
  the distance by driving the slider, *Stays where it is* leaves it alone so that only the head follows.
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

1. *Learn the lens*: the motor runs to both ends of the ring (percent 0 to 100 of the travel).
2. *Ends of the ring*: turn the ring (hold *Ring −* / *Ring +*) to the closest focus and press *This is
   macro*, then to infinity and press *This is infinity*. The ring is never sent past them, and infinity
   counts as a mark: a person at infinity has the size 0.
3. *Subjects in focus*: with a person in the picture (the whole body), turn the ring until they are sharp and
   press *The subject is in focus now*. The ring position, the person's size and the iPhone's own lens
   position are stored; the distance in metres is optional (shown only). One mark plus infinity is enough,
   two marks are better.
4. *Focus follows the person*: choose *Size of the person* or *iPhone focus*, switch it on. Targets are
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

Ring position is close to a straight line in the person's size (the size is one over the distance), so two
points make the map; more marks bend it. The iPhone source uses `lensPosition` of the phone's autofocus, if the
camera reports it: the app writes what it reports into `~/Library/Logs/edelkrone Tracker.log` ("camera focus
state"). Not yet tried on a real motor: start with the switch off, check *Ring −* / *Ring +*, then follow.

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

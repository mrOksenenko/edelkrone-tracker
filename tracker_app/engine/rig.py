"""The edelkrone equipment: one thread owns it, the window only asks.

Safety built in:
  * nothing is driven by tracking unless armed
  * a command older than 0.5 s counts as zero (frozen camera or window)
  * pan/tilt stay inside a range around where tracking was switched on
  * the slider slows and stops at its limits
  * stop() works at any moment, also while a long job is running
  * a drawing ends with the laser off: on stop, on any error and on disconnect
  * keypoints: the slider stops at its end, at a turn, when it is blocked or when the position is lost
"""
from __future__ import annotations

import logging
import math
import queue
import threading
import time
from contextlib import suppress
from types import SimpleNamespace

from . import grouping, keys
from .settings import Settings
from .tracking import Command

PERIOD = 0.1
JOG_SPEED = 0.25
JOG_MAX_SECONDS = 60.0
LASER_SECONDS = 10.0
FOCUS_HAND_RATE = 15.0      # percent of the ring per second while a focus button is held
FOCUS_DIAL_PERIOD = 0.15    # s between targets while the wheel in the window is turned by hand
FOCUS_PERIOD = 0.5          # s between targets sent to the focus motor: every call takes the head's time
FOCUS_READ = 2.0            # s between readings of the ring position, only while tracking is off
FOCUS_SLOW = 0.08           # s: a focus call that takes longer than this is written to the log
FOCUS_QUIET = 0.3           # s the head must have been nearly still before the follower moves the ring:
FOCUS_STILL = 0.15          #   a focus move slows the head down for about half a second (seen in the recordings)
FOCUS_FORCE = 3.0           # s after which a big enough gap is closed even while the head moves
NUM_STEP = {"pan": 0.02, "tilt": 0.02, "slide": 0.01}   # degrees / cm: a target that moved less is not sent again
NUM_PERIOD = 0.2            # s: every axis gets its target at this steady pace (a write takes the link for ~90 ms)
NUM_AHEAD = 0.25            # s: the sent target is this far ahead on the target's own speed, so the head does
                            # not run out of road before the next one arrives and slow down for it
NUM_KEEPALIVE = 1.0         # s: a target is repeated at least this often while following
FOCUS_CHECKS = 5          # times the head is asked after connecting whether it kept the ring
FOCUS_CHECK_EVERY = 2.0   # s between the askings
FOCUS_BIG = 3.0             # percent: what counts as a big gap
OBSTACLE = "Obstacle: the slider cannot move. Reconnect the equipment."


def wrap(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


SHAKE_PARTS = ((0.6, 0.55, 0.0, 1.9), (1.0, 0.30, 2.3, 4.1), (1.7, 0.15, 5.0, 0.7))
#              (times the set speed, share of the set amount, phase of pan, phase of tilt): three waves that do
#              not repeat in step, so the sway does not look like a loop, and it always comes back to the middle
SHAKE_TILT = 0.7          # a hand moves less up and down than sideways


def handheld(t: float, amount: float, speed: float, head_dps: float) -> tuple[float, float]:
    """The stick command (pan, tilt) that sways the head like a hand-held camera: the speed of a bounded wave."""
    out = []
    for phase_at, size in ((2, amount), (3, amount * SHAKE_TILT)):
        dps = sum(size * part[1] * 2 * math.pi * speed * part[0] * math.cos(2 * math.pi * speed * part[0] * t
                                                                          + part[phase_at]) for part in SHAKE_PARTS)
        out.append(dps / max(head_dps, 1.0))
    return out[0], out[1]


class Rig:
    def __init__(self, settings: Settings, emit=lambda kind, data=None: None, sdk=None):
        self.s = settings
        self.emit = emit                 # called from the rig thread
        self._sdk = sdk
        self.device = None
        self.axes: set[str] = set()
        self.armed = False
        self._cmd = Command()
        self._stamp = 0.0
        self._jog = 0
        self._jog_since = 0.0
        self._hand = (0.0, 0.0)          # manual sticks: pan, tilt, -1..1
        self._hand_stamp = 0.0
        self._traced = 0.0
        self._driving = False
        self._origin = None
        self.span = None                 # (low, high) cm of the two points set in the window, or None
        self.blocked = False             # the carriage met an obstacle: nothing moves it until a reconnect
        self._stall = None               # [direction, position, seconds pushed without moving, last time]
        self._sweep_dir = 0
        self._sweep_prev = 0.0
        self._flipped = 0.0
        self._tilt_sign, self._tilt_best = -1, 1e9
        self._laser_until = 0.0
        self._plot = None                # a drawing in progress (engine.draw.Plot)
        self._keys = None                # keypoints being driven (engine.keys.Player)
        self._keys_told = 0.0
        self._slide_hand = (0, 0.0)      # slider buttons: direction -1/0/+1, when it was last repeated
        self._lit = False                # laser state during a drawing
        self._focus_ok = False           # the device knows the ends of the ring
        self._focus_fitted = False       # the head has a focus motor
        self._focus_checks = 0           # how many more times to ask the head whether it kept the ends
        self._focus_check_at = 0.0
        self._focus_want = None          # (percent, time) asked for by the follower
        self._focus_hand = (0, 0.0)      # direction of a held button, when
        self._focus_dial = None          # (percent, when) asked for by the wheel in the window
        self._shake_peak = 0.0           # how much of the stick is the hand-held sway right now
        self._focus_drag = None          # percent the marker on the bar was dragged to; the ring runs there at its own speed
        self._focus_last = None          # last percent sent
        self._focus_sent_t = 0.0
        self._focus_read_t = 0.0
        self._focus_pct = None
        self._focus_spent = 0.0          # s of link time the focus took in this round
        self._focus_thread = None        # the write to the focus motor that is under way
        self._num = None                 # the numeric targets ahead of the head: {"pan": deg, "tilt": deg, "slide": cm}
        self._num_t = 0.0
        self._num_sent = {}              # axis -> (value, time) last sent
        self._num_v = {}                 # axis -> speed of the target, deg/s or cm/s
        self._polling = False            # the position is being read on a timer (numeric follow has no stick replies)
        self._busy_t = 0.0               # when the head last had a stick command above FOCUS_STILL
        self._focus_bad = 0              # writes that failed since the last look
        self._focus_err = None
        self._plot_told = 0.0
        self._last_status = 0.0
        self._jobs: queue.Queue = queue.Queue()
        self._alive = True
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    @property
    def sdk(self):
        if self._sdk is None:
            import edelkrone
            self._sdk = edelkrone
        return self._sdk

    # ---- requests (any thread) -------------------------------------------------

    def scan(self):
        self.cancel_keys()
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("scan", self._scan))

    def connect(self, head_mac: str, module_macs: list[str]):
        self.cancel_keys()
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("connect", lambda: self._connect(head_mac, list(module_macs))))

    def disconnect(self):
        self.cancel_keys()
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("disconnect", self._disconnect))

    def arm(self) -> bool:
        if self.device is None:
            self.emit("error", "Connect a device first.")
            return False
        self.cancel_draw()
        self._origin = None
        self._sweep_dir = 0
        self._jog = 0
        self.armed = True
        self.emit("armed", True)
        return True

    def disarm(self):
        was = self.armed
        self.armed = False
        self._cmd = Command()
        if was:
            self.emit("armed", False)

    def stop(self):
        """Stop everything, now."""
        self.cancel_keys()
        self.cancel_draw()
        self.disarm()
        self._jog = 0
        self._slide_hand = (0, 0.0)
        self._hand = (0.0, 0.0)
        self._focus_hand = (0, 0.0)
        self._focus_dial = None
        self._focus_drag = None
        self._focus_want = None
        self._laser_until = min(self._laser_until, time.monotonic()) if self._laser_until else 0.0
        device = self.device
        if device is not None:
            threading.Thread(target=lambda: self._safely(device.move.stop), daemon=True).start()

    def set_command(self, cmd: Command):
        self._cmd = cmd
        self._stamp = time.monotonic()

    def hand(self, pan: float, tilt: float):
        """Manual sticks. Must be repeated while held: a value older than 0.5 s is dropped."""
        if pan or tilt:
            self.cancel_draw()
            self.disarm()
            self._hand_stamp = time.monotonic()
        self._hand = (pan, tilt)

    def jog(self, direction: int):
        """Hold-to-drive slider: -1, 0, +1. No limits, so it is only for measuring the rail."""
        if direction:
            self.cancel_keys()
            self.cancel_draw()
            self.disarm()
            self._jog_since = time.monotonic()
        self._jog = direction

    def slide_hand(self, direction: int):
        """Slider (or boom) buttons in the window. Must be repeated while held: after 0.5 s it counts as zero.
        No ends: the carriage goes where it is driven, and an obstacle stops it (see `_push_slide`)."""
        if direction and not self.blocked:
            self.cancel_keys()
            self._slide_hand = (direction, time.monotonic())
        else:
            self._slide_hand = (0, 0.0)

    def slide_to(self, cm: float):
        self.cancel_keys()
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("slide", lambda: self._slide_to(cm)))

    def lens_changed(self):
        """Another lens is chosen: the ends the head keeps are of the lens it was swept for, and of no other."""
        if self.s.focus_learned_lens and self.s.focus_learned_lens != self.s.lens_name:
            self._focus_ok, self._focus_checks = False, 0
            self._focus_want, self._focus_drag, self._focus_dial = None, None, None
        elif not self._focus_ok and self.device is not None and self._focus_fitted:
            self._focus_checks, self._focus_check_at = 1, 0.0        # back to the swept lens: ask the head again

    def _check_ring(self, now: float):
        """Asks the head whether it still knows the ends of the ring. It only reads: the motor does not move.
        Asked a few times, as the head's state can arrive a little after the connection."""
        if self._focus_ok or not self._focus_checks or now < self._focus_check_at or self.armed:
            return
        if self.s.focus_learned_lens and self.s.focus_learned_lens != self.s.lens_name:
            self._focus_checks = 0
            self.emit("say", f"The ring was last learned for {self.s.focus_learned_lens}. "
                             f"For {self.s.lens_name} press Learn the ring.")
            return
        self._focus_checks -= 1
        self._focus_check_at = now + FOCUS_CHECK_EVERY
        try:
            percent = self.device.focus.percent()
        except Exception as e:
            if not self._focus_checks:
                logging.info("focus: the head does not know the ring (%s: %s)", type(e).__name__, e)
                self.emit("say", "The head does not know the ring (it has been switched off): press Learn the ring.")
            return
        self._focus_checks = 0
        self._focus_ok = True
        self._focus_pct = self._focus_last = percent
        logging.info("focus: the head kept the ring of %s, no sweep needed", self.s.lens_name)
        self.emit("focus_pos", percent)

    def focus_setup(self):
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("focus", self._focus_setup))

    @property
    def focus_ready(self) -> bool:
        return self._focus_ok and self.device is not None

    def head_ahead(self, activity: float):
        """How hard the tracker is about to drive the head (0..1), from its own forecast: the stick it aims for
        and the speed of the subject. While that is above FOCUS_STILL the head counts as busy, so the ring
        waits for the pause the forecast shows, instead of cutting into a move."""
        if activity > FOCUS_STILL:
            self._busy_t = time.monotonic()

    def focus_target(self, percent: float):
        """The follower's ring position. Must be repeated: after 0.5 s it counts as gone."""
        self._focus_want = (max(0.0, min(100.0, percent)), time.monotonic())

    def focus_hand(self, direction: int):
        """Focus buttons in the window; repeat while held."""
        self._focus_hand = (direction, time.monotonic()) if direction else (0, 0.0)

    def focus_dial(self, percent: float):
        """The focus wheel in the window: the ring goes to this place. Repeat while the wheel is held."""
        self._focus_dial = (max(0.0, min(100.0, percent)), time.monotonic())

    def focus_drag(self, percent: float):
        """The marker on the bar in the window: the ring runs to this place at no more than `focus_drag_rate`
        percent per second. Said once, it is kept until the ring is there or something else takes over."""
        self._focus_drag = max(0.0, min(100.0, percent))

    def focus_read(self, name: str):
        """Read the ring position now and report it as ("focus_read", (name, percent))."""
        self._jobs.put(("focus", lambda: self._focus_reading(name)))

    def focus_to(self, percent: float):
        self.cancel_draw()
        self._jobs.put(("focus", lambda: self._focus_to(percent)))

    def laser(self):
        self.cancel_draw()
        self.disarm()
        self._jobs.put(("laser", self._laser_on))

    def draw(self, plot) -> bool:
        """Drive the head along a drawing. The spot it points at now is the centre."""
        if self.device is None or not {"pan", "tilt"} <= self.axes:
            self.emit("error", "Drawing needs a device with pan and tilt.")
            return False
        if plot.light and not self._has_laser():
            self.emit("error", "This device has no laser. Connect the HeadPLUS.")
            return False
        self.cancel_draw()
        self.cancel_keys()
        self.disarm()                    # no move.stop() here: it would cut into the first nudge
        self._jog = 0
        self._hand = (0.0, 0.0)
        self._plot = plot
        return True

    @property
    def drawing(self) -> bool:
        return self._plot is not None

    def cancel_draw(self):
        plot = self._plot
        if plot is not None:
            plot.cancelled = True

    def play_keys(self, plan: keys.Plan) -> bool:
        """Drive the slider through the keypoints. Head tracking, if on, goes on at the same time."""
        if self.device is None or "slide" not in self.axes:
            self.emit("error", "Keypoints need a slider or a jib boom.")
            return False
        self.cancel_draw()
        why = OBSTACLE if self.blocked else keys.problem(plan, None)
        if why:
            self.emit("error", why)
            return False
        self._jog = 0
        self._keys = keys.Player(plan)
        return True

    def update_keys(self, plan: keys.Plan):
        """Change the speed, the slowing and the wait of a run in progress. The points and the mode stay."""
        player = self._keys
        if player is None or player.done or not 0.0 < plan.speed <= 1.0:
            return
        player.plan.speed, player.plan.ease = plan.speed, plan.ease
        player.plan.slow_cm, player.plan.dwell = plan.slow_cm, plan.dwell

    @property
    def keys_running(self) -> bool:
        return self._keys is not None

    def cancel_keys(self):
        if self._keys is not None and not self._keys.done:
            self._keys.fail("")

    def _has_laser(self) -> bool:
        return "target" in {c.name.lower() for c in self.device.info.capabilities}

    def close(self):
        self.stop()
        self._jobs.put(("quit", self._quit))
        if self._thread.is_alive():
            self._thread.join(timeout=8.0)

    # ---- the rig thread --------------------------------------------------------

    def _safely(self, call):
        try:
            call()
        except Exception as e:
            self.emit("error", f"{type(e).__name__}: {e}")

    def _run(self):
        while self._alive:
            try:
                name, job = self._jobs.get_nowait()
            except queue.Empty:
                pass
            else:
                self.emit("busy", name)
                self._safely(job)
                self.emit("busy", "")
                continue
            self._focus_spent = 0.0
            self._tick()
            time.sleep(max(0.0, PERIOD - self._focus_spent))     # a focus call takes its time out of the pause,
                                                                 # so that the head keeps its rhythm

    def _tick(self):
        if self.device is None:
            return
        try:
            self.drive(time.monotonic())
            now = time.monotonic()
            self._check_ring(now)
            self._focus_safely(now)
            if self._laser_until and now >= self._laser_until:
                self._laser_off()
            if now - self._last_status > 0.25:
                self._last_status = now
                self._report()
        except Exception as e:
            self.disarm()
            self._jog = 0
            self.cancel_draw()
            self._end_plot()
            self.cancel_keys()
            self._end_keys()
            self.emit("error", f"Device link: {type(e).__name__}: {e}")
            with suppress(Exception):
                self.device.move.stop()

    def drive(self, now: float):
        """One step: decide what to send and send it."""
        if self._plot is not None:
            self._drive_plot(now)
            return
        axes = {}
        self._shake_peak = 0.0
        fresh = now - self._stamp < 0.5
        player = self._keys_speed(now)       # None: no keypoint run, else the slide speed
        if self.armed:
            cmd = self._cmd if fresh else Command()
            if cmd.search:
                pan, tilt = self._sweep(cmd.search, now)
                slide = 0.0
            else:
                self._sweep_dir = 0
                pan, tilt = self._hold_in_range(cmd.pan, cmd.tilt)
                slide = self._limit_slide(cmd.slide)
            if not self.armed:               # a backstop fired while deciding
                return
            if self.s.handheld and not cmd.search:
                shake = handheld(now, self.s.handheld_amount, self.s.handheld_speed, self.s.head_dps)
                pan, tilt = (max(-1.0, min(1.0, v + d)) for v, d in zip((pan, tilt), shake))
                self._shake_peak = max(abs(d) for d in shake)
            for name, value in (("pan", pan), ("tilt", tilt), ("slide", slide)):
                if name in self.axes:
                    axes[name] = value
        elif any(self._hand) and now - self._hand_stamp < 0.5:
            inverted = (self.s.invert_pan, self.s.invert_tilt)     # same sense as tracking
            for name, value, invert in zip(("pan", "tilt"), self._hand, inverted):
                if name in self.axes:
                    axes[name] = value * self.s.hand_speed * (-1 if invert else 1)
        elif self._jog and "slide" in self.axes and now - self._jog_since < JOG_MAX_SECONDS:
            axes = {"slide": self._jog * JOG_SPEED}
        direction, stamp = self._slide_hand
        if player is not None and "slide" in self.axes:      # the keypoints decide the slider, not the follow
            axes["slide"] = player
        elif direction and "slide" in self.axes and now - stamp < 0.5:      # a button is held
            sign = -1 if self.s.invert_slide_hand else 1
            axes["slide"] = self._push_slide(direction * sign * self.s.slide_hand_speed, now)
        if self.armed and now - self._traced > 1.0:           # for finding out what went wrong
            self._traced = now
            pose = self._pose()
            logging.info("drive %s | pan %s tilt %s", {k: round(v, 2) for k, v in axes.items()},
                         pose.pan_deg, pose.tilt_deg)
        if self.armed and self.s.numeric_follow and player is None and not direction and axes:
            self._send_numeric(axes, now)
        else:
            self._send(axes)

    def _keys_speed(self, now: float):
        """The slide speed of the keypoint run, or None when there is none."""
        player = self._keys
        if player is None:
            return None
        pos = self._slide_pos()
        speed = 0.0 if player.done else player.step(now, pos)
        if player.done and player.blocked:
            player.error = OBSTACLE
            self._obstacle()
        if player.done:
            self._end_keys()
            return None
        if now - self._keys_told >= 0.2:
            self._keys_told = now
            self.emit("keys", {"phase": player.phase, "index": player.index, "target": player.target,
                               "position": pos, "speed": speed})
        return speed

    def _end_keys(self):
        player, self._keys = self._keys, None
        if player is None:
            return
        if player.error and not player.blocked:      # an obstacle has its own message
            self.emit("error", player.error)
        self.emit("keys_done", {"ok": player.finished, "error": player.error})

    def _send_numeric(self, axes: dict, now: float):
        """Follows with absolute targets instead of the stick.

        The tracker's speed for each axis moves a target ahead of the head (at that speed, never further than
        `num_lead_*` ahead of where the head really is) and the target is sent to the firmware, which plans
        the way to it itself. The focus motor is driven the same way, so the two do not take the head out of
        the stick mode and stop it.

        Smoothness: the speed of the target eases toward the tracker's (`num_smooth`), each axis is sent at a
        steady pace instead of whenever it happened to have moved, and what is sent is a little ahead of the
        target on its own speed, so the firmware's planner never finds the road ending between two orders
        and brakes for it."""
        device = self.device
        session = getattr(device, "_session", None) or device.focus._session
        pose = device.status.pose
        fields = {"pan": "pan_deg", "tilt": "tilt_deg", "slide": "slide_cm"}
        if self.s.swap_axes:
            axes = {{"pan": "tilt", "tilt": "pan"}.get(k, k): v for k, v in axes.items()}
        if not self._polling:
            self._polling = True
            with suppress(Exception):
                device.poll_position(every=0.15)
        if self._num is None:
            self._num = {k: getattr(pose, f) for k, f in fields.items() if getattr(pose, f, None) is not None}
            self._num_t, self._num_sent, self._num_v = now, {}, {k: 0.0 for k in self._num}
        dt = min(max(now - self._num_t, 0.0), 0.3)
        self._num_t = now
        window = self.slide_window()
        for axis, value in axes.items():
            here = getattr(pose, fields.get(axis, ""), None)
            if axis not in self._num or here is None or (axis == "slide" and (not self.s.slide_follow or window is None)):
                continue
            if axis == "slide":
                rate, lead = value * self.s.slide_cm_s, self.s.num_lead_cm
            else:
                rate, lead = value * self.s.head_dps, self.s.num_lead_deg
            tau = self.s.num_smooth                         # the speed of the target eases toward what is asked
            speed = self._num_v.get(axis, 0.0)
            speed += (rate - speed) * (1.0 - math.exp(-dt / tau) if tau > 0.01 else 1.0)
            self._num_v[axis] = speed
            target = max(here - lead, min(here + lead, self._num[axis] + speed * dt))
            if axis == "slide" and window is not None:
                target = max(window[0], min(window[1], target))
            self._num[axis] = target
            last = self._num_sent.get(axis)
            if last is not None and now - last[1] < NUM_PERIOD:
                continue
            sent = max(here - lead, min(here + lead, target + speed * NUM_AHEAD))
            if axis == "slide" and window is not None:
                sent = max(window[0], min(window[1], sent))
            if last is None or abs(sent - last[0]) >= NUM_STEP[axis] or now - last[1] >= NUM_KEEPALIVE:
                target = sent
                command = {"pan": session.commands.numeric_pan_move, "tilt": session.commands.numeric_tilt_move,
                           "slide": session.commands.numeric_slide_move}[axis](target)
                session.send(command)
                self._num_sent[axis] = (target, now)
        self._driving = True

    def _send(self, axes: dict):
        self._num = None                                 # the stick takes over: the targets start again from the pose
        if self._polling:
            self._polling = False
            if self.device is not None:
                with suppress(Exception):
                    self.device.poll_position()         # back to the usual rate
        if axes:
            if self.s.swap_axes:
                axes = {{"pan": "tilt", "tilt": "pan"}.get(k, k): v for k, v in axes.items()}
            self.device.move.joystick(**axes)
            self._driving = True
            if max([abs(v) for k, v in axes.items() if k in ("pan", "tilt")] or [0.0]) > FOCUS_STILL + self._shake_peak:     # the sway is no move
                self._busy_t = time.monotonic()
        elif self._driving:
            self._driving = False
            self.device.move.stop()

    def _drive_plot(self, now: float):
        plot = self._plot
        if self._laser_until:                    # the aiming laser is still on
            self._laser_off()
        pose = self._pose()
        right, up = plot.step(now, pose.pan_deg, pose.tilt_deg)
        if plot.done:
            self._end_plot()
            return
        if plot.laser != self._lit:              # before the motors: out first, then stop
            self._light(plot.laser)
        axes = {}
        if right or up:
            axes = {"pan": right * (-1 if self.s.invert_pan else 1),
                    "tilt": up * (-1 if self.s.invert_tilt else 1)}
        self._send(axes)
        if now - self._plot_told >= 0.1:
            self._plot_told = now
            self.emit("draw", {"phase": plot.phase, "position": plot.position, "lit": plot.laser,
                               "progress": plot.progress, "countdown": plot.countdown,
                               "seconds": plot.seconds})

    def _light(self, on: bool):
        self._lit = on
        self._learn("LASER_ON" if on else "ABORT")

    def _end_plot(self):
        plot, self._plot = self._plot, None
        if plot is None:
            return
        if self._lit:
            self._safely(lambda: self._light(False))
            self._lit = False
        self._driving = False
        if self.device is not None:
            self._safely(self.device.move.stop)
        if plot.error:
            self.emit("error", plot.error)
        rates = [r for r in plot.rate if r]
        self.emit("draw_done", {"ok": not plot.error and not plot.cancelled, "error": plot.error,
                                "seconds": plot.seconds, "light": plot.light,
                                "rate": sum(rates) / len(rates) if len(rates) == 2 else 0.0})

    def _pose(self):
        pose = self.device.status.pose
        if not self.s.swap_axes:
            return pose
        return SimpleNamespace(pan_deg=pose.tilt_deg, tilt_deg=pose.pan_deg, slide_cm=pose.slide_cm)

    def _ensure_origin(self):
        pose = self._pose()
        if self._origin is None and pose.pan_deg is not None:
            self._origin = (pose.pan_deg, pose.tilt_deg)
        return pose

    def _hold_in_range(self, pan, tilt):
        pose = self._ensure_origin()
        if self._origin is None:
            return 0.0, 0.0
        out = [pan, tilt]
        limits = (self.s.pan_range, self.s.tilt_range)
        for i, pos in enumerate((pose.pan_deg, pose.tilt_deg)):
            if pos is None or self._origin[i] is None:
                continue
            delta = wrap(pos - self._origin[i])
            if abs(delta) > limits[i] + 30.0:          # the direction assumption is wrong
                self.disarm()
                self.emit("error", "The head went far past its limits: tracking is off.")
                return 0.0, 0.0
            if abs(delta) >= limits[i] and out[i] * delta > 0:
                out[i] = 0.0                           # no further out; back is allowed
        return out[0], out[1]

    def _sweep(self, first_dir, now):
        pose = self._ensure_origin()
        if self._origin is None or pose.pan_deg is None:
            return 0.0, 0.0
        if not self._sweep_dir:
            self._sweep_dir, self._sweep_prev = first_dir, 1e9
            self._tilt_sign, self._tilt_best = -1, 1e9
        off = abs(wrap(pose.pan_deg - self._origin[0]))
        if off >= 0.9 * self.s.pan_range and off > self._sweep_prev + 0.3 and now - self._flipped > 1.5:
            self._sweep_dir, self._flipped = -self._sweep_dir, now
        self._sweep_prev = off
        tilt = 0.0
        if pose.tilt_deg is not None and self._origin[1] is not None:
            d = pose.tilt_deg - self._origin[1]
            if abs(d) > 4.0:
                if abs(d) > self._tilt_best + 2.0:     # going the wrong way: flip
                    self._tilt_sign, self._tilt_best = -self._tilt_sign, abs(d)
                self._tilt_best = min(self._tilt_best, abs(d))
                tilt = self._tilt_sign * (0.12 if d > 0 else -0.12)
        return self._sweep_dir * self.s.search_speed, tilt

    def pose_now(self):
        """(pan_deg, tilt_deg, slide_cm) as the device last reported, or None. For the tracking record."""
        device = self.device
        if device is None:
            return None
        try:
            pose = self._pose()
            return pose.pan_deg, pose.tilt_deg, pose.slide_cm
        except Exception:
            return None

    def _slide_pos(self):
        if self.device is None or "slide" not in self.axes:
            return None
        return self._pose().slide_cm

    def slide_window(self):
        """The working stretch of the rail: between the two points, when both are set."""
        return self.span

    def _obstacle(self):
        if self.blocked:
            return
        self.blocked = True
        self._jog, self._slide_hand = 0, (0, 0.0)
        logging.info("slider: obstacle at %s cm", self._slide_pos())
        self.emit("obstacle", OBSTACLE)

    def _push_slide(self, speed: float, now: float) -> float:
        """A held button: the speed to send, watching that the carriage really moves. The time pushed without
        moving adds up over separate presses; it starts over when the carriage moves or the direction changes."""
        pos = self._slide_pos()
        if not speed or pos is None or self.blocked:
            return 0.0
        if abs(speed) < keys.FLOOR:                    # too slow to turn the motor: says nothing about obstacles
            return speed
        direction, mark = keys.sign(speed), self._stall
        if mark is None or mark[0] != direction or abs(pos - mark[1]) >= keys.STALL_DISTANCE:
            self._stall = [direction, pos, 0.0, now]
            return speed
        mark[2] += max(0.0, min(now - mark[3], 0.2))
        mark[3] = now
        if mark[2] > keys.STALL_SECONDS:
            self._obstacle()
            return 0.0
        return speed

    def _limit_slide(self, speed):
        pos, window = self._slide_pos(), self.slide_window()
        if not speed or pos is None or window is None:
            return 0.0
        room = pos - window[0] if speed < 0 else window[1] - pos
        if room <= 0:
            return 0.0
        return speed * min(1.0, max(0.3, room / 6.0))   # slow down near the end

    def slide_problem(self) -> str | None:
        """Why the slider cannot be driven, in words, or None."""
        if self.device is None or "slide" not in self.axes:
            return None
        if self.blocked:
            return OBSTACLE
        if self._slide_pos() is None:
            return ("The slider does not report its position, so it is not moved. Check the module and its cable, "
                    "then Scan and Connect again.")
        return None

    def _report(self):
        status = self.device.status
        pose = status.pose
        self.emit("status", {
            "pan": pose.pan_deg, "tilt": pose.tilt_deg, "slide": pose.slide_cm,
            "battery": getattr(status, "battery_percent", None),
            "window": self.slide_window(), "slide_problem": self.slide_problem(),
        })

    # ---- jobs ------------------------------------------------------------------

    def _scan(self):
        found = grouping.scan(self.sdk)
        if self.device is not None:
            info = self.device.info
            if not any(f["mac"] == info.mac for f in found):
                found.append({"name": info.name, "mac": info.mac, "signal": None,
                              "layout": "connected", "modules": list(info.modules), "head": grouping.is_head(info.name), "tilted": None})
        self.emit("units", found)

    def _connect(self, head_mac, module_macs):
        self._disconnect()
        kwargs = {"mac": head_mac}
        if module_macs:
            kwargs["with_modules"] = module_macs
        device = self.sdk.connect(**kwargs)
        self.attach(device)

    def attach(self, device):
        """Take over a connected device (also used by the tests with a stand-in)."""
        self.axes = {a.name.lower() for a in device.info.axes}
        with suppress(Exception):
            device.poll_position()
            time.sleep(0.8)
            device.refresh()
        self.device = device
        self.span, self.blocked, self._stall = None, False, None
        self._focus_ok, self._focus_last, self._focus_want = False, None, None
        caps = {c.name.lower() for c in device.info.capabilities}
        self.emit("connected", {"name": device.info.name, "axes": sorted(self.axes),
                                "modules": list(device.info.modules), "focus": "focus" in caps,
                                "laser": "target" in caps})
        self._focus_fitted = "focus" in caps
        self._focus_checks = 0
        if self._focus_fitted:                       # a unit that kept the lens ends since it was switched on
            self._focus_checks, self._focus_check_at = FOCUS_CHECKS, 0.0
            self._check_ring(time.monotonic())

    def _disconnect(self):
        self.cancel_keys()
        self._end_keys()
        self._end_plot()
        device, self.device = self.device, None
        self.axes = set()
        self.span, self.blocked, self._stall = None, False, None
        if device is not None:
            with suppress(Exception):
                device.move.stop()
            with suppress(Exception):
                device.disconnect()
            self.emit("disconnected")

    def _quit(self):
        if self._laser_until:
            self._laser_off()
        self._disconnect()
        self._alive = False

    def _need(self, axis=None):
        if self.device is None:
            raise RuntimeError("No device is connected.")
        if axis and axis not in self.axes:
            raise RuntimeError("The connected group does not have this axis.")

    def _slide_to(self, cm):
        self._need("slide")
        if self.blocked:
            return
        window = self.slide_window()
        if window:
            cm = max(window[0], min(window[1], cm))
        self.device.move.to(slide_cm=cm)

    def _focus_setup(self):
        """Learns the ends of the lens ring: the motor sweeps it from one end to the other (10 to 25 s).

        The SDK's `setup()` only does that once after the unit is switched on: a second call returns
        at once, and so does one after another lens is put on. This is what the button is for, so
        the sweep is started again here, by the SDK's own routine for it (the one `setup()` uses)."""
        self._need()
        self._focus_want, self._focus_hand, self._focus_dial, self._focus_drag = None, (0, 0.0), None, None
        self._focus_ok = False                       # the loop leaves the motor alone while it sweeps
        self._focus_join()
        module = self.device.focus
        logging.info("focus: learning the ring, the motor sweeps the lens end to end")
        self.emit("focus_sweep", True)
        began = time.monotonic()
        try:
            module.setup(timeout=120.0)             # the motor reference, and the first sweep after switching on
            sweep = getattr(module, "_discover_limits", None)
            if sweep is not None and time.monotonic() - began < 3.0:
                logging.info("focus: the unit already knew the ends, sweeping again")
                sweep(timeout=45.0)
                module.setup(timeout=120.0)         # takes the new ends into use
        finally:
            self.emit("focus_sweep", False)
        logging.info("focus: the ring is learned (%.0f s)", time.monotonic() - began)
        self._focus_ok, self._focus_checks = True, 0
        self.s.focus_learned_lens = self.s.lens_name
        self.s.save()
        self._focus_pct = self._focus_last = self.device.focus.percent()
        self.emit("focus", self._focus_pct)

    def _focus_to(self, percent):
        self._need()
        self._focus_want, self._focus_hand, self._focus_drag = None, (0, 0.0), None
        self._focus_pct = self._focus_last = self.device.focus.move_to_percent(percent)
        self.emit("focus", self._focus_pct)

    def _focus_reading(self, name):
        self._need()
        self._focus_pct = self.device.focus.percent()
        self.emit("focus_read", (name, self._focus_pct))

    def _focus_safely(self, now):
        """A focus motor that does not answer must not stop the head: it stops following and says so."""
        try:
            self._focus_step(now)
            self._focus_failed = 0
        except Exception as e:
            self._focus_failed = getattr(self, "_focus_failed", 0) + 1
            if self._focus_failed >= 3:
                self._focus_want, self._focus_hand, self._focus_failed = None, (0, 0.0), 0
                self._focus_ok = False
                self.emit("error", f"Focus motor: {type(e).__name__}: {e}. Learn the lens again to carry on.")

    def _focus_step(self, now):
        """Streams ring positions to the focus motor: what a held button or the follower asks for.
        The device moves the ring itself, at its own pace, and stops at the ends it learned."""
        if not self._focus_ok or self.device is None or self._plot is not None:
            return
        if self._focus_bad:                  # the write made on the side failed: say so from here
            self._focus_bad, err = 0, self._focus_err
            raise err
        target = None
        direction, stamp = self._focus_hand
        dial = self._focus_dial is not None and now - self._focus_dial[1] < 0.5
        dragging = False
        if dial:
            self._focus_drag = None
            target = self._focus_dial[0]
        elif self._focus_drag is not None:
            base = self._focus_last if self._focus_last is not None else self._focus_pct
            goal = self._focus_drag
            if base is None or abs(goal - base) < 0.05:
                self._focus_drag = None                      # arrived
            else:
                step = max(self.s.focus_drag_rate, 1.0) * FOCUS_DIAL_PERIOD
                target = base + max(-step, min(step, goal - base))
                dragging = True
        elif direction and now - stamp < 0.5:
            base = self._focus_last if self._focus_last is not None else self._focus_pct
            if base is not None:
                target = max(0.0, min(100.0, base + direction * FOCUS_HAND_RATE * FOCUS_PERIOD))
        elif self._focus_want is not None and now - self._focus_want[1] < 0.5:
            target = self._focus_want[0]
        if target is not None and now - self._focus_sent_t >= (FOCUS_DIAL_PERIOD if dial or dragging else FOCUS_PERIOD):
            gap = FOCUS_BIG if self._focus_last is None else abs(target - self._focus_last)
            if dial or dragging:
                go = gap >= 0.05                             # the wheel is for the finest adjustment, nothing is held back
            elif direction and now - stamp < 0.5:
                go = gap >= 0.3                              # a button held by hand is not held back
            else:                                            # the follower waits for the head to be still
                quiet = now - self._busy_t >= FOCUS_QUIET
                overdue = now - self._focus_sent_t >= FOCUS_FORCE
                go = (quiet and gap >= max(self.s.focus_deadband, 0.1)) or (overdue and gap >= FOCUS_BIG)
                if self.s.numeric_follow and self.armed:     # all axes take numeric targets: nothing to wait for
                    go = gap >= max(self.s.focus_deadband, 0.1)
            if go:
                if self._focus_send(target):
                    self._focus_last = target
                    self._focus_sent_t = now
                    if dragging:
                        self.emit("focus_pos", target)       # the marker follows the ring as it is sent
        if self.armed or (self._focus_want is not None and now - self._focus_want[1] < 2.0):
            return                          # while the head is being driven it gets the link to itself
        if now - self._focus_read_t >= FOCUS_READ and self._focus_drag is None:
            self._focus_read_t = now
            began = time.monotonic()
            self._focus_pct = self.device.focus.percent()
            self._focus_slow("read", began)
            self.emit("focus_pos", self._focus_pct)

    def _focus_send(self, target):
        """Hands a ring position to the focus motor without making the head wait.

        The write takes the link for 90-150 ms. Done between two stick commands it left the head
        without a command for twice as long, and the head stood still at every focus move. So it is
        written from a thread of its own, straight on the link (the focus has no reply to wait for),
        while the loop is in its pause. One write at a time; a target that arrives meanwhile is
        dropped, the next one is newer anyway."""
        if self._focus_thread is not None and self._focus_thread.is_alive():
            return False
        session = self.device.focus._session
        self._focus_thread = threading.Thread(target=self._focus_write, args=(session, target), daemon=True)
        self._focus_thread.start()
        return True

    def _focus_write(self, session, target):
        began = time.monotonic()
        try:
            command = session.commands.numeric_focus_move_percent(target)
            link = getattr(session, "_link", None)
            if link is not None and hasattr(command, "encode"):
                link.write(command.channel, command.encode())
            else:
                session.send(command)
            self._focus_bad = 0
        except Exception as e:
            self._focus_err, self._focus_bad = e, self._focus_bad + 1
        took = time.monotonic() - began
        if took > FOCUS_SLOW:
            logging.info("focus send took %.0f ms (on the side, the head did not wait)", took * 1000)

    def _focus_join(self, timeout=2.0):
        thread = self._focus_thread
        if thread is not None:
            thread.join(timeout)

    def _focus_slow(self, what, began):
        took = time.monotonic() - began
        self._focus_spent = getattr(self, "_focus_spent", 0.0) + took
        if took > FOCUS_SLOW:
            logging.info("focus %s took %.0f ms (the head waited)", what, took * 1000)

    # The range laser has no public call in SDK 0.1.5; this uses the SDK's own internal
    # "learn" command, the same one the edelkrone app uses to light the laser.
    def _learn(self, name):
        from edelkrone.protocol._generated.head_module import LibHeadModuleMk2TargetLearnArgument as Learn
        session = self.device.point._session
        session.send(session.commands.point.learn(0, getattr(Learn, name)))

    def _laser_on(self):
        self._need()
        self._learn("LASER_ON")
        self._laser_until = time.monotonic() + LASER_SECONDS
        self.emit("laser", True)

    def _laser_off(self):
        self._laser_until = 0.0
        if self.device is not None:
            self._safely(lambda: self._learn("ABORT"))
        self.emit("laser", False)

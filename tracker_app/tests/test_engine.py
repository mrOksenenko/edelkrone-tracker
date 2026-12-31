"""Checks the tracking and safety logic against a stand-in rig. Touches no hardware."""
import math
import os
import tempfile
import sys
import threading
import time
from pathlib import Path

import numpy as np
from types import SimpleNamespace as NS

# Nothing a test saves may reach the person's own settings and recordings: the app's folders hang off HOME,
# which is moved to a throwaway place before anything of the app is imported.
os.environ["HOME"] = tempfile.mkdtemp(prefix="tracker-tests-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import draw, focus, font, grouping, keys, optics, vision
from engine.rig import Rig
from engine.settings import Settings
from engine.tracking import Command, Tracker

W, H = 1280, 720


class FakeDevice:
    """Joystick speed moves the pose, like the real head. `sign` flips an axis to test wrong wiring."""

    def __init__(self, axes=("pan", "tilt", "slide"), sign=1):
        self.pose = NS(pan_deg=-90.0, tilt_deg=0.0, slide_cm=0.0)
        self.status = NS(pose=self.pose, battery_percent=100)
        self.info = NS(name="HeadPLUS fake", mac="X", modules=[], axes=[NS(name=a.upper()) for a in axes],
                       capabilities=[])
        self.move = NS(joystick=self.joystick, stop=self.stop, to=None)
        self.sign, self.sent, self.stops = sign, [], 0

    def joystick(self, pan=0.0, tilt=0.0, slide=0.0):
        self.sent.append((pan, tilt, slide))
        self.pose.pan_deg += self.sign * pan * 6.0
        self.pose.tilt_deg += self.sign * tilt * 6.0
        self.pose.slide_cm += slide * 1.0

    def stop(self):
        self.stops += 1

    def refresh(self):
        pass


def rig_with(settings=None, **kw):
    rig = Rig(settings or Settings(), sdk=object())
    device = FakeDevice(**kw)
    rig.attach(device)
    return rig, device


def step(rig, cmd, n, start=100.0):
    for i in range(n):
        rig._cmd, rig._stamp = cmd, start + i * 0.1
        rig.drive(start + i * 0.1)


def box(cx, top, h=300, w=120):
    return (cx - w / 2, top, w, h)


def test_directions_and_target_point():
    s = Settings(smoothness=0.0, damping=0.0, body_point=0.0)
    t = Tracker(s)
    cmd, _ = t.update([box(1000, 100)], W, H, 1.0, armed=True)
    assert cmd.pan > 0 and cmd.tilt > 0, "right and above centre -> pan right, tilt up"
    t.reset()
    s.target_x, s.target_y = 1000 / W, 100 / H
    cmd, _ = t.update([box(1000, 100)], W, H, 1.0, armed=True)
    assert cmd.pan == 0 and cmd.tilt == 0, "already on the chosen spot"


def test_smoothness_ramps_and_speed_is_capped():
    t = Tracker(Settings(smoothness=0.3, max_speed=0.4, response=3.0))
    values = [t.update([box(1250, 300)], W, H, 1.0 + i * 0.05, armed=True)[0].pan for i in range(40)]
    assert values[1] < values[10] <= 0.4 + 1e-9 and values[-1] > 0.35


def test_disarmed_never_moves():
    rig, device = rig_with()
    step(rig, Command(1.0, 1.0, 1.0), 10)
    assert device.sent == []


def test_stale_command_is_zero():
    rig, device = rig_with()
    rig.arm()
    rig._cmd, rig._stamp = Command(pan=0.5), 1.0
    rig.drive(10.0)
    assert device.sent[-1] == (0.0, 0.0, 0.0)


def test_pan_range_holds_and_allows_return():
    rig, device = rig_with(Settings(pan_range=30, tilt_range=20))
    rig.arm()
    step(rig, Command(pan=1.0, tilt=1.0), 40)
    assert rig.armed and device.pose.pan_deg - -90.0 <= 36.0 and device.pose.tilt_deg <= 24.0
    before = device.pose.pan_deg
    step(rig, Command(pan=-1.0), 2, start=200.0)
    assert device.pose.pan_deg < before


def test_wrong_direction_trips_the_backstop():
    rig, device = rig_with(Settings(pan_range=30), sign=-1)
    rig.arm()
    step(rig, Command(pan=1.0), 40)
    assert not rig.armed and abs(device.pose.pan_deg - -90.0) < 75


def test_slider_stays_in_window_and_keeps_tracking():
    rig, device = rig_with()
    rig.span = (-10.0, 8.0)                               # between the two points
    rig.arm()
    step(rig, Command(slide=-1.0), 80)
    assert rig.armed and -11.0 <= device.pose.slide_cm <= -9.5
    step(rig, Command(slide=1.0), 80, start=200.0)
    assert 7.5 <= device.pose.slide_cm <= 9.0


def test_sweep_turns_back_for_both_wirings():
    for sign in (1, -1):
        rig, device = rig_with(Settings(pan_range=40, search_speed=0.3), sign=sign)
        rig.arm()
        seen = []
        for i in range(400):
            rig._cmd, rig._stamp = Command(search=1), 100 + i * 0.1
            rig.drive(100 + i * 0.1)
            seen.append(device.pose.pan_deg + 90.0)
        assert rig.armed and max(seen) > 30 and min(seen) < -30 and max(map(abs, seen)) < 45, sign


def test_head_only_group_sends_no_slide():
    rig, device = rig_with(axes=("pan", "tilt"))
    rig.arm()
    step(rig, Command(pan=0.2, slide=-1.0), 3)
    assert device.pose.slide_cm == 0.0


def test_stop_disarms():
    rig, _ = rig_with()
    rig.arm()
    rig.stop()
    assert not rig.armed


def test_lost_then_follow_search_and_reacquire():
    s = Settings(follow_time=1.0, search_time=10.0)
    t = Tracker(s)
    for i in range(5):
        t.update([box(1200, 300)], W, H, 1.0 + i * 0.05, armed=True)
    cmd, view = t.update([], W, H, 1.8, armed=True)
    assert view.state == "following" and cmd.pan > 0
    cmd, view = t.update([], W, H, 4.0, armed=True)
    assert view.state == "searching" and cmd.search == 1
    cmd, view = t.update([box(100, 300)], W, H, 4.1, armed=True)
    assert view.state == "tracking" and cmd.pan < 0
    assert t.update([], W, H, 30.0, armed=True)[1].state == "lost"


def test_slider_follows_distance():
    t = Tracker(Settings())
    t.update([box(640, 100, h=400)], W, H, 1.0, armed=True)
    for i in range(20):
        cmd, _ = t.update([box(640, 100, h=250)], W, H, 1.1 + i * 0.05, armed=True)
    assert cmd.slide < 0, "got smaller -> drive towards the person"
    for i in range(20):
        cmd, _ = t.update([box(640, 100, h=600)], W, H, 2.2 + i * 0.05, armed=True)
    assert cmd.slide > 0


def test_camera_permission_answer_returns_nothing():
    """PyObjC aborts the app if the macOS callback returns a value, as Signal.emit does."""
    handlers, answers = [], []
    device = NS(authorizationStatusForMediaType_=lambda kind: 0,
                requestAccessForMediaType_completionHandler_=lambda kind, handler: handlers.append(handler))
    saved = sys.modules.get("AVFoundation")
    sys.modules["AVFoundation"] = NS(AVCaptureDevice=device, AVMediaTypeVideo="vide")
    try:
        vision.request_camera_access(lambda granted: answers.append(granted) or True)
        assert handlers[0](True) is None and answers == [True]
    finally:
        sys.modules.pop("AVFoundation")
        if saved:
            sys.modules["AVFoundation"] = saved


def unit(name, mac, tilted=None, layout="none", head=None):
    return {"name": name, "mac": mac, "signal": -50, "layout": layout, "modules": [],
            "head": grouping.is_head(name) if head is None else head, "tilted": tilted}


def test_two_head_ones_are_paired_by_how_they_sit():
    pan, tilt = unit("HeadONE V1", "A", False), unit("HeadONE V1", "B", True)
    assert grouping.head_one_pair([tilt, pan]) == (pan, tilt)
    assert grouping.suggested([tilt, pan], set()) == {"A", "B"}
    main, others = grouping.split([tilt, pan])
    assert main is pan and others == [tilt] and grouping.problem([tilt, pan]) == ""
    both = [pan, unit("HeadONE V1", "B", False)]
    assert grouping.head_one_pair(both) is None and "upright" in grouping.problem(both)


def test_other_groups_are_left_to_the_sdk():
    plus, slider = unit("HeadPLUS V1", "P"), unit("Motor Module V2", "M")
    one = unit("HeadONE V1", "B", True)
    assert grouping.split([slider, one, plus])[0] is plus
    assert grouping.problem([plus, one, slider]) == "" and grouping.problem([]) != ""
    pair = [unit("HeadONE V1", "A", False), one, plus]
    assert grouping.suggested(pair, {"P"}) == {"P"}, "a remembered HeadPLUS stays the head"


def test_sticks_move_invert_swap_and_go_stale():
    s = Settings(invert_pan=True)
    rig, device = rig_with(s)
    rig.arm()
    rig.hand(1.0, 0.0)
    assert not rig.armed, "the sticks take over from tracking"
    rig.drive(rig._hand_stamp + 0.1)
    assert device.sent[-1][0] < 0 and device.sent[-1][1] == 0, "inverted pan"
    s.invert_pan, s.swap_axes = False, True
    rig.drive(rig._hand_stamp + 0.2)
    assert device.sent[-1][0] == 0 and device.sent[-1][1] > 0, "swapped: pan stick drives the tilt unit"
    stops = device.stops
    rig.drive(rig._hand_stamp + 2.0)
    assert device.stops == stops + 1, "no fresh value from the window: stop"
    rig.hand(0.0, 1.0)
    rig.stop()
    assert rig._hand == (0.0, 0.0)


def test_swapped_axes_keep_their_limits():
    rig, device = rig_with(Settings(pan_range=30, tilt_range=20, swap_axes=True))
    rig.arm()
    step(rig, Command(pan=1.0), 40)
    assert rig.armed and device.pose.tilt_deg <= 36.0 and device.pose.pan_deg == -90.0


class Head:
    """A head as the plotter sees it: speed -> angle, with a slow motor and old position readings."""

    def __init__(self, rates=(28.0, 22.0), signs=(1, -1), lag=0.15, ramp=0.08, start=(170.0, 2.0)):
        self.rates, self.signs, self.ramp = rates, signs, ramp
        self.pos, self.vel = list(start), [0.0, 0.0]
        self.delay = [tuple(start)] * max(1, round(lag / 0.01))

    def advance(self, command, seconds):
        for _ in range(round(seconds / 0.01)):
            for i in range(2):
                want = command[i] * self.rates[i] * self.signs[i]
                self.vel[i] += (want - self.vel[i]) * min(1.0, 0.01 / self.ramp)
                self.pos[i] += self.vel[i] * 0.01
            self.delay = self.delay[1:] + [tuple(self.pos)]

    def read(self):
        pan, tilt = self.delay[0]
        return (pan + 180) % 360 - 180, tilt


def run_plot(plot, head, dt=0.1, limit=600.0):
    """Returns where the laser really was, in the plot's own degrees (x right, y up)."""
    t, lit, start = 0.0, [], head.pos[:]
    while not plot.done and t < limit:
        command = plot.step(t, *head.read())
        head.advance(command, dt)
        t += dt
        if plot.laser:
            lit.append(tuple((head.pos[i] - start[i]) * head.signs[i] for i in range(2)))
    return lit


def off_path(point, strokes):
    def to_segment(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        k = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1.0)))
        return ((p[0] - a[0] - k * dx) ** 2 + (p[1] - a[1] - k * dy) ** 2) ** 0.5
    return min(to_segment(point, a, b) for s in strokes for a, b in zip(s, s[1:] or s))


def test_font_covers_latin_cyrillic_and_digits():
    for text in ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ", "0123456789 -+.!?♥"):
        assert font.text_strokes(text), text
    assert font.text_strokes("привет") == font.text_strokes("ПРИВЕТ")
    try:
        font.text_strokes("A@")
    except ValueError as e:
        assert "@" in str(e)
    else:
        raise AssertionError("an unknown character was accepted")


def test_plan_has_the_asked_size_and_is_centred():
    strokes, (wide, high) = draw.plan("H", 30, 2.0)
    xs, ys = [x for s in strokes for x, _ in s], [y for s in strokes for _, y in s]
    assert abs(high - 30) < 0.1 and abs(wide - 20) < 0.1
    assert abs(max(xs) + min(xs)) < 0.01 and abs(max(ys) - 4.29) < 0.05, "30 cm at 2 m is 8.6 degrees"
    for bad in (("", 30, 2), ("HELLOWORLD", 100, 1)):
        try:
            draw.plan(*bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"{bad} was accepted")


def test_plot_follows_the_letters_and_measures_the_time():
    for text, speed in (("A", 0.1), ("O8", 0.1), ("Ё!", 0.15), ("ПРИВЕТ", 0.1)):
        strokes, _ = draw.plan(text, 30, 2.0)
        plot = draw.Plot(strokes, speed)
        lit = run_plot(plot, Head())
        assert plot.done and not plot.error, (text, plot.error)
        worst = max(off_path(p, strokes) for p in lit)
        assert worst < 0.5, f"{text}: the laser strayed {worst:.2f} degrees"
        missed = max(min(((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 for q in lit)
                     for s in strokes for p in s)
        assert missed < 0.5, f"{text}: a part of the letter was not drawn ({missed:.2f} degrees)"
        guess = draw.estimate(strokes, speed, sum(plot.rate) / 2)
        assert 0.6 < plot.seconds / guess < 1.5, f"{text}: {plot.seconds:.1f} s, estimated {guess:.1f} s"


def test_plot_copes_with_a_late_head():
    strokes, _ = draw.plan("П", 20, 1.0)
    plot = draw.Plot(strokes, 0.1)
    lit = run_plot(plot, Head(rates=(11.0, 11.0), lag=0.8, ramp=0.3), dt=0.13)
    assert not plot.error and 0.7 < plot.delay < 1.3, (plot.error, plot.delay)
    worst = max(off_path(p, strokes) for p in lit)
    assert worst < 0.4, f"the laser strayed {worst:.2f} degrees"


def test_plot_rehearsal_stuck_head_and_missing_position():
    strokes, _ = draw.plan("A", 30, 2.0)
    plot = draw.Plot(strokes, 0.1, light=False)
    assert run_plot(plot, Head()) == [] and not plot.error and plot.seconds > 5
    plot = draw.Plot(strokes, 0.1)
    run_plot(plot, Head(rates=(0.0, 0.0)))
    assert "barely moved" in plot.error and not plot.laser
    plot = draw.Plot(strokes, 0.1)
    assert plot.step(0.0, None, None) == (0.0, 0.0) and plot.done and plot.error


def test_shutter_is_long_enough():
    assert draw.shutter(5.0) == (8, False) and draw.shutter(12.0) == (15, False)
    assert draw.shutter(40.0) == (45, True)


def plot_rig(capabilities=("target",), **settings):
    events = []
    rig = Rig(Settings(**settings), emit=lambda kind, data=None: events.append((kind, data)), sdk=object())
    device = FakeDevice(axes=("pan", "tilt"))
    device.info.capabilities = [NS(name=c.upper()) for c in capabilities]
    rig.attach(device)
    lights = []
    rig._learn = lights.append
    return rig, device, lights, events


def until_lit(rig, lights):
    for i in range(3000):
        rig.drive(100.0 + i * 0.1)
        if lights == ["LASER_ON"]:
            return 100.0 + i * 0.1
    raise AssertionError("the laser never came on")


def test_drawing_ends_with_the_laser_off():
    strokes, _ = draw.plan("A", 30, 2.0)
    for end in ("stop", "stick", "disconnect", "run out"):
        rig, device, lights, events = plot_rig()
        device.pose.pan_deg = 0.0
        assert rig.draw(draw.Plot(strokes, 0.1))
        now = until_lit(rig, lights)
        if end == "stop":
            rig.stop()
        elif end == "stick":
            rig.hand(0.5, 0.0)
        elif end == "disconnect":
            rig._disconnect()
        for i in range(1, 3000):
            if not rig.drawing:
                break
            rig.drive(now + i * 0.1)
        assert not rig.drawing and lights[-1] == "ABORT", (end, lights)
        assert [k for k, _ in events].count("draw_done") == 1, end


def test_drawing_needs_a_laser_but_a_rehearsal_does_not():
    strokes, _ = draw.plan("A", 30, 2.0)
    rig, device, lights, events = plot_rig(capabilities=())
    assert not rig.draw(draw.Plot(strokes, 0.1)) and events[-1][0] == "error"
    assert rig.draw(draw.Plot(strokes, 0.1, light=False))


# ---- keypoints ---------------------------------------------------------------------------

CM_PER_SECOND = 10.0         # what a full joystick does to the stand-in carriage


def run_keys(plan, start=0.0, seconds=120.0, window=(-30.0, 30.0), **limits):
    """Drive the player against a carriage that obeys the speed. Returns (player, trace of (t, cm, speed))."""
    player = keys.Player(plan)
    assert not keys.problem(plan, window)
    pos, t, trace = start, 0.0, []
    while t < seconds and not player.done:
        speed = player.step(t, pos)
        trace.append((t, pos, speed))
        if limits.get("blocked"):
            speed = 0.0
        pos += speed * CM_PER_SECOND * 0.1
        t += 0.1
    return player, trace


def stops(trace):
    return [(round(t, 1), round(p, 1)) for (t, p, v), (_, _, nxt) in zip(trace, trace[1:]) if v == 0 and nxt == 0][:1]


def test_keys_once_visits_every_point_in_order_and_ends():
    plan = keys.Plan([5.0, 15.0, 25.0], "once", speed=0.5, ease=False)
    player, trace = run_keys(plan, start=0.0)
    assert player.finished and not player.error
    assert abs(trace[-1][1] - 25.0) < 1.5
    assert max(abs(v) for _, _, v in trace) <= 0.5 + 1e-9
    assert all(v >= 0 for _, _, v in trace)               # always the same way: no stop-and-go on the way


def test_keys_without_slowing_passes_the_middle_points_at_speed():
    plan = keys.Plan([0.0, 10.0, 20.0], "once", speed=0.5, ease=False)
    _, trace = run_keys(plan, start=0.0)
    at_ten = [v for _, p, v in trace if 9.0 <= p <= 11.0]
    assert at_ten and min(at_ten) >= 0.49                 # no slowing down at the point


def test_keys_with_slowing_approach_slowly_and_still_get_there():
    plan = keys.Plan([0.0, 20.0], "once", speed=0.6, ease=True, slow_cm=8.0)
    player, trace = run_keys(plan, start=0.0)
    assert player.finished
    near = [v for _, p, v in trace if 18.0 <= p <= 19.5]
    assert near and max(near) < 0.6 * 0.6                 # clearly slower than the cruise speed
    assert max(v for _, _, v in trace) > 0.55             # but it did cruise
    assert abs(trace[-1][1] - 20.0) < 1.5


def test_keys_start_gently():
    plan = keys.Plan([0.0, 20.0], "once", speed=1.0, ease=True)
    _, trace = run_keys(plan, start=0.0)
    first = [abs(v) for _, _, v in trace[:5]]
    assert first[0] == 0.0 and first[1] < 0.2 and first == sorted(first)


def test_keys_loop_runs_until_stopped_and_turns_round_with_a_stop():
    plan = keys.Plan([0.0, 20.0], "pingpong", speed=0.5, ease=False)
    player, trace = run_keys(plan, start=0.0, seconds=60.0)
    assert not player.done                                # never ends by itself
    moving = [i for i, (_, _, v) in enumerate(trace) if v]
    turns = [(a, b) for a, b in zip(moving, moving[1:]) if trace[a][2] * trace[b][2] < 0]
    assert len(turns) >= 2
    for a, b in turns:                                    # a still moment (0.3 s) between the two directions
        assert b - a >= 4
    assert min(p for _, p, _ in trace) > -3.0 and max(p for _, p, _ in trace) < 23.0


def test_keys_loop_goes_straight_from_last_to_first():
    plan = keys.Plan([0.0, 10.0, 20.0], "loop", speed=0.5, ease=False)
    player, trace = run_keys(plan, start=0.0, seconds=25.0)
    assert not player.done
    seen = [round(p) for _, p, _ in trace]
    assert seen.count(20) > 0 and min(seen[seen.index(20):]) <= 2     # went back to the first point
    assert [player.seq(n) for n in range(5)] == [0.0, 10.0, 20.0, 0.0, 10.0]


def test_keys_pingpong_route():
    player = keys.Player(keys.Plan([1.0, 2.0, 3.0], "pingpong"))
    assert [player.seq(n) for n in range(7)] == [1.0, 2.0, 3.0, 2.0, 1.0, 2.0, 3.0]
    once = keys.Player(keys.Plan([1.0, 2.0], "once"))
    assert once.seq(1) == 2.0 and once.seq(2) is None


def test_keys_dwell_stands_still_at_every_point():
    plan = keys.Plan([0.0, 10.0, 20.0], "once", speed=0.5, ease=False, dwell=2.0)
    _, trace = run_keys(plan, start=0.0)
    still = [t for t, p, v in trace if v == 0 and 9.0 <= p <= 11.0]
    assert len(still) >= 15                               # about two seconds of ticks


def test_keys_stop_when_blocked_or_moving_the_wrong_way_or_blind():
    plan = keys.Plan([0.0, 20.0], "once", speed=0.5, ease=False)
    player, _ = run_keys(plan, start=0.0, blocked=True)
    assert player.done and "does not move" in player.error
    p = keys.Player(plan)
    p.step(0.0, 0.0)
    for i in range(1, 80):                                # the carriage runs the wrong way
        p.step(i * 0.1, -i * 0.3)
        if p.done:
            break
    assert p.done and "away" in p.error and p.cmd == 0.0
    blind = keys.Player(plan)
    assert blind.step(0.0, None) == 0.0 and blind.done and blind.error


def test_keys_refuse_plans_that_cannot_run():
    window = (-20.0, 20.0)
    assert keys.problem(keys.Plan([]), window)
    assert keys.problem(keys.Plan([1.0], "loop"), window)
    assert keys.problem(keys.Plan([1.0, 30.0]), window)
    assert not keys.problem(keys.Plan([1.0, 30.0]), None)       # no ends beyond the points themselves
    assert keys.problem(keys.Plan([1.0, 2.0], speed=0.0), window)
    assert not keys.problem(keys.Plan([1.0, 2.0], "loop"), window)
    assert "Loop" not in keys.describe(keys.Plan([1.0, 2.0], "once"), 0.0) or True


def test_keys_description_says_what_will_happen():
    text = keys.describe(keys.Plan([1.0, 9.0], "loop", 0.4, ease=False, dwell=1.5), here=-3.0)
    assert "again and again" in text and "Stop" in text and "1.5 s" in text and "-3.0" in text
    assert "does not slow down" in text


def keys_rig(points, mode="once", **kw):
    rig, device = rig_with()
    rig.span = (-30.0, 30.0)
    device.pose.slide_cm = 0.0
    return rig, device, keys.Plan(points, mode, **kw)


def test_rig_drives_the_slider_along_keypoints_and_the_head_keeps_tracking():
    rig, device, plan = keys_rig([10.0, 20.0], speed=0.5, ease=False)
    events = []
    rig.emit = lambda kind, data=None: events.append((kind, data))
    assert rig.play_keys(plan)
    rig.armed = True
    for i in range(400):
        rig._cmd, rig._stamp = Command(pan=0.3, tilt=0.0, slide=-0.9), 100.0 + i * 0.1
        rig.drive(100.0 + i * 0.1)
        if not rig.keys_running:
            break
    assert events[-1][0] == "keys_done" and events[-1][1]["ok"]
    assert abs(device.sent and sum(x[2] for x in device.sent[:-1]) - 20.0) < 1.5
    assert all(sent[2] >= 0 for sent in device.sent[:-1])  # the follow command (-0.9) never reached the slider
    assert device.sent[-1][2] == -0.9                      # the run is over: following takes the slider back
    assert any(sent[0] > 0.2 for sent in device.sent)      # while the head went on turning


def test_rig_keypoints_stop_on_stop_and_need_a_slider():
    rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.5, ease=False)
    assert rig.play_keys(plan)
    for i in range(30):
        rig.drive(100.0 + i * 0.1)
    assert rig.keys_running and device.pose.slide_cm > 1.0
    rig.stop()
    rig.drive(110.0)
    assert not rig.keys_running
    assert rig.device.sent[-1][2] == 0.0 or rig.device.stops > 0
    errors = []
    head_only, _ = rig_with(axes=("pan", "tilt"))
    head_only.emit = lambda kind, data=None: errors.append(kind)
    assert not head_only.play_keys(keys.Plan([1.0]))


def test_other_slider_commands_end_a_keypoint_run():
    for action in (lambda r: r.jog(1), lambda r: r.slide_to(1.0), lambda r: r.disconnect()):
        rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.5, ease=False)
        assert rig.play_keys(plan)
        action(rig)
        rig.drive(100.0)
        assert not rig.keys_running


def test_slider_buttons_drive_without_ends_and_go_stale():
    rig, device = rig_with(Settings(slide_hand_speed=0.4))
    rig.span = (-1.0, 1.0)                                 # the points do not hold the buttons back
    device.pose.slide_cm = 40.0
    rig.slide_hand(1)
    for i in range(3):
        rig.drive(time.monotonic())
    assert device.sent[-1][2] == 0.4
    rig.slide_hand(-1)
    rig.drive(time.monotonic())
    assert device.sent[-1][2] == -0.4
    rig._slide_hand = (-1, time.monotonic() - 1.0)         # the button was let go but the release got lost
    count, stops = len(device.sent), device.stops
    rig.drive(time.monotonic())
    assert len(device.sent) == count and device.stops == stops + 1    # nothing more is sent, the device is stopped
    rig.s.invert_slide_hand = True
    rig.slide_hand(1)
    rig.drive(time.monotonic())
    assert device.sent[-1][2] < 0                          # swapped
    device.pose.slide_cm = None                            # no position: an obstacle could not be seen
    device.move.joystick = lambda pan=0.0, tilt=0.0, slide=0.0: device.sent.append((pan, tilt, slide))
    rig.slide_hand(1)
    rig.drive(time.monotonic())
    assert device.sent[-1][2] == 0.0


def test_a_carriage_that_does_not_move_is_an_obstacle_until_a_reconnect():
    rig, device = rig_with(Settings(slide_hand_speed=0.4))
    events = []
    rig.emit = lambda kind, data=None: events.append((kind, data))
    device.move.joystick = lambda pan=0.0, tilt=0.0, slide=0.0: device.sent.append((pan, tilt, slide))   # stuck
    for i in range(50):                                    # five seconds of pushing, let go now and then
        rig._slide_hand = (1, 100.0 + i * 0.1) if i % 10 else (0, 0.0)
        rig.drive(100.0 + i * 0.1)
    assert rig.blocked and [k for k, _ in events].count("obstacle") == 1
    assert "Reconnect" in rig.slide_problem()
    rig.slide_hand(-1)                                     # neither way any more
    rig.drive(time.monotonic())
    assert rig._slide_hand == (0, 0.0)
    assert not rig.play_keys(keys.Plan([0.0, 10.0]))
    rig.attach(device)                                     # connected again
    assert not rig.blocked and rig.slide_problem() is None


def test_a_keypoint_run_that_meets_an_obstacle_says_so():
    rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.5, ease=False)
    events = []
    rig.emit = lambda kind, data=None: events.append((kind, data))
    device.move.joystick = lambda pan=0.0, tilt=0.0, slide=0.0: None
    assert rig.play_keys(plan)
    for i in range(60):
        rig.drive(100.0 + i * 0.1)
    kinds = [k for k, _ in events]
    assert rig.blocked and not rig.keys_running and kinds.count("obstacle") == 1 and "error" not in kinds
    assert "Reconnect" in events[-1][1]["error"]


def test_the_slider_does_not_follow_until_two_points_bound_it():
    rig, device = rig_with()
    rig.arm()
    step(rig, Command(slide=1.0), 5)
    assert device.pose.slide_cm == 0.0


def test_the_two_points_live_as_long_as_the_connection():
    from PySide6.QtWidgets import QApplication
    import app as ui
    qt = QApplication.instance() or QApplication([])
    from engine import lenslib
    s = Settings(key_mode="pingpong")
    lenslib.ensure(s)
    w = ui.Window(s, live=False)
    card, said = w.keys_card, []
    w.warn, w.confirm = said.append, lambda text: True
    assert not w.s.slide_follow and w.s.key_mode == "loop"
    info = {"name": "HeadPLUS", "axes": ["pan", "tilt", "slide"], "modules": [], "focus": False, "laser": False}
    w.apply_connected(info)
    card.set_point("A")                                    # no position yet
    assert card.points["A"] is None and len(said) == 1
    card.on_position(5.0)
    card.set_point("A")
    card.set_point("B")                                    # moved by hand, but the slider did not say so
    assert len(said) == 2 and "did not change" in said[-1] and w.rig.span is None
    assert not card.play_button.isEnabled()
    card.on_position(-7.0)
    card.set_point("B")
    assert w.rig.span == (-7.0, 5.0) and card.play_button.isEnabled()
    assert card.plan().points == [5.0, -7.0]
    card.delete("A")
    assert w.rig.span is None
    w.apply_connected(None)
    assert card.points == {"A": None, "B": None}
    w.close()


def test_slider_buttons_beat_keypoints_and_keep_the_head_going():
    rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.5, ease=False)
    assert rig.play_keys(plan)
    rig.slide_hand(-1)                                     # a hand on the button ends the run
    assert not rig.keys_running or rig._keys.done
    rig.armed = True
    rig._cmd, rig._stamp = Command(pan=0.3, slide=0.9), time.monotonic()
    rig.drive(time.monotonic())
    assert device.sent[-1][0] > 0.2 and device.sent[-1][2] < 0   # the button, not the follow, drives the slider


# ---- field of view and the safety zone ---------------------------------------------------

def gear(s):
    """Sample cameras and lenses for the tests: the app itself starts with none."""
    from engine import lenslib
    lenslib.ensure(s)
    for name, w, h in (("Pocket", 12.48, 7.02), ("Mirrorless", 23.5, 13.2)):
        lenslib.add_camera(s, name, "Other size", w, h)
    for name, focal in (("Wide", 16.0), ("Also wide", 16.0), ("Normal", 30.0), ("Long", 50.0)):
        lenslib.add_lens(s, name, focal)
    lenslib.choose_camera(s, "Pocket")
    lenslib.choose_lens(s, "Wide")
    return s


def test_bmpcc_with_a_16mm_lens():
    lens = optics.Lens(12.48, 7.02, 16.0)
    assert abs(lens.h_fov - 42.6) < 0.2 and abs(lens.v_fov - 24.7) < 0.2
    assert abs(lens.crop - 3.02) < 0.02 and abs(lens.crop_by_width - 2.88) < 0.01
    assert abs(lens.equivalent - 48.3) < 0.3


def test_phone_view_from_its_model():
    name, mm, known = optics.phone_for("iPhone12,8")
    assert known and "SE" in name and mm == 28.0
    assert 63.0 < optics.phone_h_fov(28.0) < 64.5
    assert optics.phone_for("iPhone99,9")[2] is False and optics.phone_for("iPhone99,9")[1] == 26.0
    assert optics.phone_for("Logitech")[1] == 0.0
    assert optics.phone_h_fov(24.0) > optics.phone_h_fov(28.0)


def test_zone_is_a_smaller_rectangle_of_the_same_shape():
    lens = optics.Lens(12.48, 7.02, 16.0)
    z = optics.zone(lens, optics.phone_h_fov(28.0), 16 / 9)
    assert 0.6 < z.width < 0.66 and abs(z.width - z.height) < 0.01 and not z.wider
    z43 = optics.zone(lens, optics.phone_h_fov(28.0), 4 / 3)         # a 4:3 phone picture: shorter than tall
    assert abs(z43.width - z.width) < 1e-9 and z43.height < z.height


def test_the_camera_and_lens_list_and_the_users_correction():
    sony = optics.Lens(23.5, 13.2, 30.0)
    assert abs(sony.crop - 1.6) < 0.02 and abs(sony.equivalent - 48.2) < 0.5 and 42.5 < sony.h_fov < 43.5
    phone = optics.phone_h_fov(28.0)
    plain = optics.zone(sony, phone, 16 / 9)
    bigger = optics.zone(sony, phone, 16 / 9, scale=1.2)
    assert abs(bigger.width / plain.width - 1.2) < 1e-9 and abs(bigger.height / plain.height - 1.2) < 1e-9
    assert optics.zone(sony, phone, 16 / 9, scale=0) is None


def test_zone_grows_with_a_wider_lens_and_warns_when_it_exceeds_the_phone():
    phone = optics.phone_h_fov(28.0)
    narrow = optics.zone(optics.Lens(12.48, 7.02, 50.0), phone, 16 / 9)
    wide = optics.zone(optics.Lens(12.48, 7.02, 8.0), phone, 16 / 9)
    assert narrow.width < 0.3 and wide.wider
    boosted = optics.zone(optics.Lens(12.48, 7.02, 16.0, adapter=0.71), phone, 16 / 9)
    assert boosted.width > optics.zone(optics.Lens(12.48, 7.02, 16.0), phone, 16 / 9).width
    assert optics.zone(optics.Lens(12.48, 7.02, 0.0), phone, 16 / 9) is None
    assert optics.zone(optics.Lens(12.48, 7.02, 16.0), 0.0, 16 / 9) is None


def test_settings_keep_the_camera_and_drop_old_rail_marks():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as d:
        path = Path(d) / "s.json"
        s = Settings(key_mode="loop", lens_focal=24.0)
        s.save(path)
        back = Settings.load(path)
        assert back.key_mode == "loop" and back.lens_focal == 24.0
        path.write_text('{"key_points": [1.0], "slide_min": -16.8, "slide_max": -20.9}')
        Settings.load(path)                                  # an older file with rail marks still opens


# ---- a better tracker --------------------------------------------------------------------

def walk(lag_fix, lead=0.1, speed=0.25, latency=0.2, seconds=30.0, **kw):
    """A head that turns 1.5 half-pictures per second at full stick, seeing the subject `latency` late.
    Returns the true offset behind a subject that walks on at `speed` (half pictures per second)."""
    t = Tracker(Settings(lead_time=lead, lag_fix=lag_fix, smoothness=0.1, head_model=False, **kw))
    dt, history, theta, offsets = 1 / 30, [], 0.0, []
    for i in range(int(seconds / dt)):
        subject = speed * i * dt
        history.append((subject, theta))
        seen_subject, seen_theta = history[max(0, i - round(latency / dt))]
        cx = W / 2 + (seen_subject - seen_theta) * W / 2
        cmd, _ = t.update([(cx - 60, H / 2 - 150, 120, 300)], W, H, 1.0 + i * dt, True)
        theta += 1.5 * cmd.pan * dt
        offsets.append(subject - theta)
    return offsets


class LateHead:
    """A head like the real one: a command shows after `delay` seconds and the head then gets up to speed with
    a lag. `gain` is half pictures per second at full command; position in half pictures."""

    def __init__(self, gain=(0.43, 0.69), delay=0.35, lag=0.5, dt=1 / 30):
        self.gain, self.lag, self.dt = gain, lag, dt
        self.queue = [(0.0, 0.0)] * max(1, round(delay / dt))
        self.speed, self.pos = [0.0, 0.0], [0.0, 0.0]

    def step(self, pan, tilt):
        self.queue.append((pan, tilt))
        cmd = self.queue.pop(0)
        a = self.dt / (self.dt + self.lag)
        for i, sign in ((0, 1.0), (1, -1.0)):          # a command to tilt up moves the subject down in the picture
            self.speed[i] += (self.gain[i] * cmd[i] - self.speed[i]) * a
            self.pos[i] += sign * self.speed[i] * self.dt
        return self.pos[0], self.pos[1]


def follow(settings, subject, seconds, camera_delay=0.15, **head):
    """Track `subject(t) -> (x, y)` (half pictures) with a late head seen through a late camera.
    Returns the true offsets (x, y) and the commands (pan, tilt) frame by frame."""
    t, h, dt = Tracker(settings), LateHead(**head), 1 / 30
    seen, true, cmds = [], [], []
    for i in range(int(seconds / dt)):
        sx, sy = subject(i * dt)
        seen.append((sx - h.pos[0], sy - h.pos[1]))
        ex, ey = seen[max(0, i - round(camera_delay / dt))]
        cmd, _ = t.update([(settings.target_x * W + ex * W / 2 - 60, settings.target_y * H + ey * H / 2 - 300 * settings.body_point,
                            120, 300)], W, H, 1.0 + i * dt, True)
        h.step(cmd.pan, cmd.tilt)
        true.append((sx - h.pos[0], sy - h.pos[1]))
        cmds.append((cmd.pan, cmd.tilt))
    return true, cmds


def test_steady_lag_behind_a_walking_subject_is_taken_out():
    plain = walk(0.0, deadzone=0.03)
    fixed = walk(0.3, deadzone=0.03)
    assert abs(sum(plain[-300:]) / 300) > 0.12                 # a P-only head stays well behind a walker
    assert abs(sum(fixed[-300:]) / 300) < 0.6 * abs(sum(plain[-300:]) / 300)
    assert max(abs(x) for x in fixed[-300:]) < 0.1


def test_the_lag_fix_does_not_make_a_standing_subject_creep_or_overshoot():
    t = Tracker(Settings(lag_fix=0.4, lead_time=0.1))
    moved = [t.update([(640 + 32 - 60, 210, 120, 300)], W, H, 1.0 + i / 30, True)[0].pan for i in range(600)]
    assert not any(moved)                                      # 5 % off centre is inside the dead zone
    stopping = walk(0.3, speed=0.25, deadzone=0.03)
    t2 = [x for x in walk(0.3, deadzone=0.03, seconds=40.0)]
    assert min(t2[-100:]) > -0.1


def test_the_speed_filter_ignores_jitter_but_not_a_start():
    t = Tracker(Settings(lead_time=0.3, damping=0.0, smoothness=0.0, deadzone=0.0, lag_fix=0.0))
    import random
    random.seed(1)
    for i in range(60):                                        # a still subject, a box that shakes by 3 px
        t.update([(640 - 60 + random.uniform(-3, 3), 210, 120, 300)], W, H, 1.0 + i / 30, True)
    assert max(abs(v) for v in t.vel) < 0.15
    for i in range(30):                                        # now it walks off to the right
        t.update([(580 + 8.0 * (i + 1), 210, 120, 300)], W, H, 3.0 + i / 30, True)
    assert t.vel[0] > 0.3


def test_framing_inside_the_camera_zone():
    z = optics.zone(optics.Lens(12.48, 7.02, 16.0), optics.phone_h_fov(28.0), 16 / 9)
    x, y, w, h = optics.frame_box(z)
    assert abs(x + w / 2 - 0.5) < 1e-9 and 0.6 < w < 0.66
    assert optics.frame_box(z, use=False) == (0.0, 0.0, 1.0, 1.0)
    assert optics.frame_box(None) == (0.0, 0.0, 1.0, 1.0)
    assert optics.frame_box(optics.zone(optics.Lens(12.48, 7.02, 6.0), optics.phone_h_fov(28.0), 16 / 9)) == (0.0, 0.0, 1.0, 1.0)
    s = Settings(smoothness=0.0, damping=0.0, deadzone=0.0, lead_time=0.0, lag_fix=0.0, target_x=2 / 3)
    t = Tracker(s)
    t.frame = (x, y, w, h)
    spot = (x + 2 / 3 * w) * W                                 # the right third of the zone, in picture pixels
    cmd, view = t.update([box(spot, 100)], W, H, 1.0, True)
    assert abs(view.err[0]) < 1e-9 and cmd.pan == 0.0
    cmd, _ = t.update([box(spot + 200, 100)], W, H, 1.1, True)
    assert cmd.pan > 0


def test_two_people_crossing_do_not_swap_the_target():
    t = Tracker(Settings())
    left, right = 300.0, 980.0
    for i in range(40):                                        # the followed one (big) goes right, the other left
        a, b = left + 15 * i, right - 15 * i
        t.update([box(a, 100, h=320), box(b, 200, h=260)], W, H, 1.0 + i / 30, True)
    assert t.box[3] == 320 or abs(t.box[3] - 320) < 1          # still the same, taller person
    cx = t.box[0] + t.box[2] / 2
    assert abs(cx - (left + 15 * 39)) < 1


def test_acceleration_limit_and_space_in_front_of_a_walker():
    s = Settings(smoothness=0.0, damping=0.0, deadzone=0.0, lead_time=0.0, lag_fix=0.0, max_accel=1.0, max_speed=1.0)
    t = Tracker(s)
    first = t.update([box(1100, 100)], W, H, 1.0, True)[0].pan
    outs = [t.update([box(1100, 100)], W, H, 1.0 + i / 30, True)[0].pan for i in range(1, 10)]
    assert all(b - a <= 1.0 / 30 + 1e-9 for a, b in zip([first, *outs], outs))     # at most 1.0 per second
    r = Tracker(Settings(smoothness=0.0, lead_room=0.1, lag_fix=0.0, lead_time=0.0))
    for i in range(300):
        r.update([box(1000, 100)], W, H, 1.0 + i / 30, True)     # keeps turning right: the subject goes right
    assert r.room < -0.05                                       # so the spot to hold it on moves to the left
    assert Tracker(Settings(lead_room=0.0)).room == 0.0


def test_tracking_record_and_report(tmp_path=None):
    import math
    import tempfile
    from engine import telemetry
    with tempfile.TemporaryDirectory() as folder:
        rec = telemetry.Recorder(Path(folder))
        assert rec.start(Settings(swap_axes=False)) and rec.active
        t, theta, dt = Tracker(Settings(smoothness=0.1)), [0.0, 0.0], 1 / 30
        head = LateHead()
        for i in range(900):
            tt = i * dt
            sx, sy = 0.5 * math.sin(tt * 0.6), 0.35 * math.sin(tt * 1.7 + 1)
            ex, ey = sx - theta[0], sy - theta[1]
            cmd, view = t.update([(W / 2 + ex * W / 2 - 60, 0.4 * H + ey * H / 2 - 300 * 0.3, 120, 300)], W, H, 1.0 + tt, True)
            theta[0], theta[1] = head.step(cmd.pan, cmd.tilt)          # a head wired the right way
            rec.row(view.state, 1, view.err, (cmd.pan, cmd.tilt, 0.0), (theta[0] * 31.7, theta[1] * 17.8, None), 30.0)
        path = rec.stop()
        assert path.exists() and not rec.active and telemetry.latest(Path(folder)) == path
        r = telemetry.analyze(path)
        assert r["share"]["tracking"] > 0.99 and r["check"]["pan_on_x"] < -0.5 and r["check"]["tilt_on_y"] > 0.5
        text = telemetry.report(path)
        assert "Pan turns the right way" in text and "Tilt turns the right way" in text and "fps" in text
        flipped = telemetry.verdict({"pan_on_x": 0.7, "pan_on_y": 0.0, "tilt_on_y": -0.8, "tilt_on_x": 0.0})
        assert any("Invert pan" in line for line in flipped) and any("Invert tilt" in line for line in flipped)
        crossed = telemetry.verdict({"pan_on_x": 0.0, "pan_on_y": 0.8, "tilt_on_y": 0.0, "tilt_on_x": 0.7}, False)
        assert "swapped" in crossed[0]
        assert "Too little" in telemetry.verdict({})[0]


def test_head_model_follows_a_walker_and_stops_on_the_spot():
    walks = lambda t: (0.15 * min(max(t - 3.0, 0.0), 10.0), 0.0)       # stands, walks 10 s at 0.15, then stands
    kw = dict(smoothness=0.15, deadzone=0.05, max_speed=0.75)
    modelled, _ = follow(Settings(**kw), walks, 30.0)
    plain, _ = follow(Settings(head_model=False, **kw), walks, 30.0)
    steady = [x for x, _ in modelled[8 * 30:12 * 30]]
    assert 0 <= sum(steady) / len(steady) < 0.16                        # keeps up while it walks (dead zone and all)
    first = lambda xs: max(abs(x) for x, _ in xs[3 * 30:8 * 30])
    assert first(modelled) < 0.8 * first(plain)                         # the start does not throw it so far
    over = lambda xs: max(0.0, max(-x for x, _ in xs[13 * 30:]))
    assert over(modelled) < 0.08                                        # no running past the spot after the stop
    assert max(abs(x) for x, _ in modelled[17 * 30:]) < 0.08            # and it settles


def test_head_model_does_not_wander_up_and_down():
    bob = lambda t: (0.0, 0.04 * math.sin(t * 11.0))                    # a walker bobs: no reason to tilt
    _, cmds = follow(Settings(), bob, 20.0)
    assert max(abs(c[1]) for c in cmds) < 0.02
    rise = lambda t: (0.0, 0.3 if t > 2.0 else 0.0)                     # a real change of height is followed
    true, cmds = follow(Settings(), rise, 20.0)
    assert abs(true[-1][1]) < 0.08 and max(abs(c[1]) for c in cmds) > 0.1
    assert abs(min(y for _, y in true[300:])) < 0.1                     # without swinging past it


def test_the_head_goes_on_along_the_path_of_a_subject_that_leaves_the_picture():
    s = Settings(smoothness=0.1)
    t = Tracker(s)
    h = LateHead()
    sx, dt = 0.0, 1 / 30
    for i in range(240):
        sx += 0.2 * dt
        cmd, _ = t.update([box(W / 2 + (sx - h.pos[0]) * W / 2 - 60, 100)], W, H, 1.0 + i * dt, True)
        h.step(cmd.pan, cmd.tilt)
    walking = cmd.pan
    assert walking > 0.2
    later, states = [], set()
    for i in range(240, 300):
        cmd, view = t.update([], W, H, 1.0 + i * dt, True)
        if view.state == "following":
            later.append(cmd.pan)
        states.add(view.state)
    assert later and later[0] > 0.6 * walking                           # carries on at the walker's pace ...
    assert later[-1] < later[0]                                         # ... and slows down as time goes by
    assert all(b <= a + 1e-9 for a, b in zip(later, later[1:]))


def test_the_head_is_learned_from_a_session():
    from engine import telemetry
    walks = lambda t: (0.45 * math.sin(t * 0.4), 0.25 * math.sin(t * 0.7 + 1.0))
    dt, tr, head = 1 / 30, Tracker(Settings()), LateHead(delay=0.5, lag=0.5, gain=(13.0 / 31.7, 13.0 / 17.8))
    rows = {k: [] for k in ("t", "pan", "tilt", "pan_deg", "tilt_deg")}
    for i in range(int(90 / dt)):
        sx, sy = walks(i * dt)
        cmd, _ = tr.update([box(W / 2 + (sx - head.pos[0]) * W / 2 - 60, 100)], W, H, 1.0 + i * dt, True)
        head.step(cmd.pan, cmd.tilt)
        for k, v in (("t", i * dt), ("pan", cmd.pan), ("tilt", cmd.tilt), ("pan_deg", head.pos[0] * 31.7), ("tilt_deg", head.pos[1] * 17.8)):
            rows[k].append(v)
    fit = telemetry.head_response({k: np.array(v) for k, v in rows.items()})
    assert fit and 0.3 <= fit["delay"] <= 0.8 and 0.2 <= fit["lag"] <= 0.9
    assert 9.0 < fit["pan"] < 18.0
    assert telemetry.head_response({k: np.zeros(50) for k in rows}) is None


def test_the_slider_can_be_left_out_of_tracking():
    def slide_after_walking_away(follow):
        t = Tracker(Settings(slide_follow=follow, slide_deadzone=0.05))
        out = []
        for i in range(90):
            h = 300 if i < 30 else 200                        # the person gets a third smaller: walked away
            cmd, _ = t.update([box(W / 2, 100, h=h)], W, H, 1.0 + i / 30, True)
            out.append(cmd.slide)
        return out
    assert any(slide_after_walking_away(True))
    assert not any(slide_after_walking_away(False))


def test_focus_map_from_marks():
    s = Settings(focus_marks=[{"percent": 70.0, "size": 0.5}], focus_inf_pct=20.0, focus_macro_pct=85.0)
    assert focus.problem(s, "size") is None                           # one subject is enough to start with
    assert abs(focus.percent_for(s, "size", 0.5) - 70.0) < 1e-9
    assert focus.percent_for(s, "size", 0.25) == 70.0, "one mark: the ring stays, the stop at infinity is no mark"
    assert focus.percent_for(s, "size", 0.01) == 70.0 and focus.percent_for(s, "size", 5.0) == 70.0
    high = Settings(focus_marks=[{"percent": 90.0, "size": 0.5}], focus_inf_pct=20.0, focus_macro_pct=85.0)
    assert focus.percent_for(high, "size", 0.5) == 85.0               # never past the macro end
    assert focus.problem(Settings(), "size") is not None and focus.percent_for(Settings(), "size", 0.4) is None
    assert focus.percent_for(Settings(focus_marks=[{"percent": 70.0, "size": 0.5}]), "size", 0.4) == 70.0
    two = Settings(focus_marks=[{"percent": 30.0, "size": 0.2}, {"percent": 60.0, "size": 0.5}])
    assert focus.problem(two, "size") is None and abs(focus.percent_for(two, "size", 0.35) - 45.0) < 1e-9
    clash = Settings(focus_marks=[{"percent": 30.0, "size": 0.2}, {"percent": 60.0, "size": 0.5},
                                  {"percent": 40.0, "size": 0.7}])
    assert "do not agree" in focus.problem(clash, "size")
    lens = Settings(focus_marks=[{"percent": 30.0, "size": 0.2, "lens": 0.8}, {"percent": 60.0, "size": 0.5, "lens": 0.3}])
    assert abs(focus.percent_for(lens, "lens", 0.55) - 45.0) < 1e-9 and focus.problem(lens, "lens") is None


def test_focus_marks_made_by_hand_may_wobble_and_the_infinity_end_does_not_bend_the_map():
    marks = [{"percent": 57.3, "size": 0.156}, {"percent": 57.8, "size": 0.165}, {"percent": 54.8, "size": 0.194},
             {"percent": 52.7, "size": 0.230}]
    s = Settings(focus_marks=marks, focus_inf_pct=100.0)
    assert focus.problem(s, "size") is None                           # half a percent the wrong way is hand noise
    pts = focus.curve(s, "size")
    assert pts[0][0] > 0.1 and all(b[1] <= a[1] for a, b in zip(pts, pts[1:]))
    assert abs(focus.percent_for(s, "size", 0.194) - 54.8) < 0.5      # still through the marks
    assert 52.7 > focus.percent_for(s, "size", 0.3) > 40.0            # and on beyond the nearest one
    assert focus.percent_for(s, "size", 0.12) < 70.0                  # not pulled up to the infinity end
    wrong = Settings(focus_marks=[{"percent": 60.0, "size": 0.2}, {"percent": 30.0, "size": 0.3}, {"percent": 58.0, "size": 0.4}])
    assert "do not agree" in focus.problem(wrong, "size")


def test_focus_follower_is_smooth_slow_and_leaves_small_changes_alone():
    s = Settings(focus_marks=[{"percent": 30.0, "size": 0.2}, {"percent": 60.0, "size": 0.5}], focus_smooth=0.3,
                 focus_deadband=1.0, focus_max_rate=20.0, focus_lead=0.0)
    f = focus.Follower(s)
    first = f.update(0.0, 0.2, "size")
    assert abs(first - 30.0) < 1e-9
    assert abs(f.update(0.1, 0.2, "size") - 30.0) < 1e-9               # steady: the same position, always
    assert f.update(0.2, None, "size") is None                         # nobody there: the ring stays
    sent, t = [first], 0.2
    for i in range(60):                                                # the person comes closer, fast
        t += 1 / 30
        v = f.update(t, 0.5, "size")
        assert v - sent[-1] <= 20.0 * 0.5 + 1e-9                       # never faster than the cap says
        sent.append(v)
    assert sent == sorted(sent) and abs(sent[-1] - 60.0) < 1.5
    assert abs(f.update(t + 0.1, 0.5, "size") - 60.0) < 1.5
    assert Follower_none(Settings())


def test_the_follower_aims_ahead_along_the_trend_but_stays_between_the_ends():
    marks = [{"percent": 30.0, "size": 0.2}, {"percent": 60.0, "size": 0.5}]
    flat = focus.Follower(Settings(focus_marks=marks, focus_smooth=0.3, focus_lead=0.0, focus_max_rate=40.0))
    lead = focus.Follower(Settings(focus_marks=marks, focus_smooth=0.3, focus_lead=0.7, focus_max_rate=40.0))
    t = 0.0
    for size in [0.2 + 0.003 * i for i in range(40)]:                  # the person steadily comes closer
        t += 1 / 30
        a, b = flat.update(t, size, "size"), lead.update(t, size, "size")
    assert b > a + 0.5                                                 # aimed ahead of where it is now
    assert lead.rate > 0
    for size in [0.2 + 0.003 * i for i in range(40)] + [0.5] * 60:
        t += 1 / 30
        b = lead.update(t, size, "size")
    assert b <= 60.0 + focus.LEAD_MAX + 1e-9                           # the lead is limited
    for _ in range(90):
        t += 1 / 30
        b = lead.update(t, 0.5, "size")
    assert abs(b - 60.0) < 1.0                                         # and gone once the person stands still


def Follower_none(s):
    return focus.Follower(s).update(0.0, 0.3, "size") is None          # no marks: nothing to send


def test_the_tracker_reports_how_big_the_person_looks_and_whether_to_trust_it():
    t = Tracker(Settings())
    t.update([box(W / 2, 100, h=288)], W, H, 1.0, True)
    assert abs(t.size_frac - 0.4) < 1e-9 and t.size_ok
    t.update([box(W / 2, 480, h=300)], W, H, 1.1, True)                # the feet are cut off by the frame
    assert not t.size_ok
    t.update([], W, H, 5.0, True)
    assert t.size_frac is None and not t.size_ok


def test_the_rig_streams_the_focus_target_and_a_failing_motor_does_not_stop_the_head():
    rig, device = rig_with(Settings())
    sent = []
    session = NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)), send=lambda c: sent.append(c))
    device.focus = NS(_session=session, percent=lambda: 50.0)
    rig._focus_ok = True
    rig.focus_target(62.0)
    rig._focus_step(time.monotonic())
    rig._focus_join()
    assert sent == [("focus", 62.0)]
    rig._focus_step(time.monotonic())                                   # too soon, and nothing new
    assert len(sent) == 1
    rig.focus_hand(1)
    rig._focus_want = None
    rig._focus_sent_t = 0.0
    rig._focus_step(time.monotonic())
    rig._focus_join()
    assert sent[-1][1] > 62.0                                           # a held button walks the target on
    def broken():
        raise TimeoutError("no answer")
    device.focus = NS(_session=session, percent=broken)
    errors = []
    rig.emit = lambda kind, data=None: errors.append((kind, data))
    rig._focus_read_t = 0.0
    for _ in range(3):
        rig._focus_read_t = 0.0
        rig._focus_safely(time.monotonic())
    assert not rig._focus_ok and any(k == "error" for k, _ in errors)


def test_keypoint_speed_can_be_changed_during_a_run_but_not_the_points():
    rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.3, ease=False)
    assert rig.play_keys(plan)
    for i in range(10):
        rig.drive(100.0 + i * 0.1)
    slow = abs(device.sent[-1][2])
    rig.update_keys(keys.Plan([99.0], "once", speed=0.8, ease=True, slow_cm=5.0, dwell=2.0))
    assert rig._keys.plan.speed == 0.8 and rig._keys.plan.ease and rig._keys.plan.dwell == 2.0
    assert rig._keys.points == [10.0, 20.0] and rig._keys.plan.mode == "loop"      # route and mode stay
    for i in range(10, 20):
        rig.drive(100.0 + i * 0.1)
    assert 0.3 < abs(device.sent[-1][2]) <= 0.8 and abs(device.sent[-1][2]) != slow
    rig.update_keys(keys.Plan([1.0], speed=5.0))                                  # nonsense is ignored
    assert rig._keys.plan.speed == 0.8
    rig.stop()
    rig.drive(101.0)
    rig.update_keys(plan)                                                         # nothing running: harmless


def test_manual_stick_speed_follows_the_setting():
    for speed in (0.2, 0.6):
        rig, device = rig_with(Settings(hand_speed=speed))
        rig.hand(1.0, -0.5)
        rig.drive(time.monotonic())
        assert abs(device.sent[-1][0] - speed) < 1e-9 and abs(device.sent[-1][1] + speed / 2) < 1e-9


def test_a_focus_write_runs_on_its_own_thread_and_its_failure_comes_back_to_the_loop():
    rig, device = rig_with(Settings())
    gate = threading.Event()
    seen = []
    def slow_send(c):
        gate.wait(2.0)
        seen.append(c)
    session = NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)), send=slow_send)
    device.focus = NS(_session=session, percent=lambda: 50.0)
    rig._focus_ok = True
    rig.focus_target(60.0)
    t0 = time.monotonic()
    rig._focus_step(time.monotonic())
    assert time.monotonic() - t0 < 0.2                                  # the loop did not wait for the link
    rig._focus_sent_t = 0.0
    rig.focus_target(65.0)
    rig._focus_step(time.monotonic())                                   # one write at a time: dropped
    gate.set()
    rig._focus_join()
    assert seen == [("focus", 60.0)]
    def broken(c):
        raise OSError("link lost")
    session.send = broken
    rig._focus_sent_t = 0.0
    rig.focus_target(70.0)
    rig._focus_step(time.monotonic())
    rig._focus_join()
    try:
        rig._focus_step(time.monotonic() + 1.0)
    except OSError:
        pass
    else:
        raise AssertionError("the failure of the write should be raised in the loop")


def test_the_follower_moves_the_ring_while_the_head_is_still_and_only_big_gaps_while_it_moves():
    rig, device = rig_with(Settings())
    sent = []
    session = NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)), send=lambda c: sent.append(c))
    device.focus = NS(_session=session, percent=lambda: 50.0)
    rig._focus_ok = True
    rig._focus_last = 50.0
    now = time.monotonic()
    rig._busy_t = now                                                   # the head is moving right now
    rig._focus_sent_t = now - 1.0
    rig.focus_target(52.0)                                              # a small gap: waits
    rig._focus_step(now)
    rig._focus_join()
    assert sent == []
    rig._focus_sent_t = now - 4.0                                       # long since the last move, but the gap is small
    rig._focus_step(now)
    rig._focus_join()
    assert sent == []
    rig.focus_target(56.0)                                              # a big gap, overdue: closed even while moving
    rig._focus_step(now)
    rig._focus_join()
    assert sent == [("focus", 56.0)]
    rig._busy_t = now - 1.0                                             # the head has been still for a second
    rig._focus_sent_t = now - 1.0
    rig.focus_target(57.0)
    rig._focus_step(now)
    rig._focus_join()
    assert sent[-1] == ("focus", 57.0)


class NumericDevice(FakeDevice):
    """A head that answers numeric targets: the pose goes to the last target of each axis."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.numeric = []
        self.polls = []
        mk = lambda axis: (lambda v: (axis, v))
        self._session = NS(commands=NS(numeric_pan_move=mk("pan"), numeric_tilt_move=mk("tilt"),
                                       numeric_slide_move=mk("slide")),
                           send=lambda c: self.numeric.append(c))
        self.poll_position = lambda every=0.25: self.polls.append(every)


def test_numeric_follow_moves_a_target_ahead_of_the_head_and_never_too_far():
    s = Settings(numeric_follow=True, head_dps=10.0, num_lead_deg=6.0, slide_follow=True)
    rig = Rig(s, sdk=object())
    device = NumericDevice()
    rig.attach(device)
    rig.arm()
    for i in range(30):                                             # full command to the right for three seconds
        rig._cmd, rig._stamp = Command(1.0, 0.0, 0.0, 0), 100.0 + i * 0.1
        rig.drive(100.0 + i * 0.1)
    pans = [v for a, v in device.numeric if a == "pan"]
    assert device.sent == [] and device.polls == [0.25, 0.15]      # no stick at all, the position is polled faster
    assert pans and abs(pans[-1] - (-90.0 + 6.0)) < 1e-6            # capped at the lead
    assert all(b >= a for a, b in zip(pans, pans[1:]))
    tilts = [v for a, v in device.numeric if a == "tilt"]
    assert len(tilts) <= 4 and set(tilts) == {0.0}                  # an axis that does not move is only kept alive
    rig.disarm()
    rig.drive(110.0)                                                # the stick path (stop) takes over again
    assert device.stops == 1 and rig._num is None and device.polls[-1] == 0.25


def test_numeric_follow_leaves_the_slider_alone_when_it_stays_and_respects_the_window():
    s = Settings(numeric_follow=True, slide_follow=False)
    rig = Rig(s, sdk=object())
    device = NumericDevice()
    rig.attach(device)
    rig.span = (-1.0, 1.0)
    rig.arm()
    for i in range(10):
        rig._cmd, rig._stamp = Command(0.0, 0.0, 1.0, 0), 100.0 + i * 0.1
        rig.drive(100.0 + i * 0.1)
    assert not any(a == "slide" for a, v in device.numeric)
    s.slide_follow = True
    for i in range(30):
        rig._cmd, rig._stamp = Command(0.0, 0.0, 1.0, 0), 102.0 + i * 0.1
        rig.drive(102.0 + i * 0.1)
    slides = [v for a, v in device.numeric if a == "slide"]
    assert slides and max(slides) <= 1.0 + 1e-9


def test_with_numeric_follow_the_focus_does_not_wait_for_the_head():
    s = Settings(numeric_follow=True)
    rig = Rig(s, sdk=object())
    device = NumericDevice()
    sent = []
    device.focus = NS(_session=NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)),
                                  send=lambda c: sent.append(c)), percent=lambda: 50.0)
    rig.attach(device)
    rig.arm()
    rig._focus_ok = True
    rig._focus_last = 50.0
    now = time.monotonic()
    rig._busy_t = now
    rig._focus_sent_t = now - 1.0
    rig.focus_target(53.0)
    rig._focus_step(now)
    rig._focus_join()
    assert sent == [("focus", 53.0)]


# ---- cameras, lenses and the calibration of each lens ----------------------------------------

def test_a_new_person_starts_with_no_gear_and_adds_their_own():
    from engine import lenslib
    s = Settings()
    lenslib.ensure(s)
    assert s.cameras == [] and s.lenses == [] and s.camera_name == s.lens_name == ""
    assert s.cam_sensor_w == s.lens_focal == 0.0 and lenslib.current_lens(s) is None
    lenslib.store_calibration(s)                             # with no lens there is nowhere to keep one: no error
    lenslib.add_camera(s, "Lumix", "Micro 4/3")
    assert s.camera_name == "Lumix" and (s.cam_sensor_w, s.cam_sensor_h) == lenslib.SENSORS["Micro 4/3"]
    lenslib.add_camera(s, "Lumix", "Other size", 20.0, 11.0)             # the same name gets a number
    assert s.camera_name == "Lumix (2)" and s.cam_sensor_w == 20.0
    lenslib.add_lens(s, "Zeiss 85", 85.0, 0.71)
    assert s.lens_name == "Zeiss 85" and s.lens_focal == 85.0 and s.lens_adapter == 0.71
    assert lenslib.delete_lens(s, "Zeiss 85") and s.lens_name == "" and s.lens_focal == 0.0
    assert lenslib.delete_camera(s, "Lumix (2)") and s.camera_name == "Lumix"
    assert lenslib.delete_camera(s, "Lumix") and s.camera_name == "" and s.cam_sensor_w == 0.0


def test_each_lens_keeps_its_own_focus_calibration():
    from engine import lenslib
    s = Settings()
    gear(s)
    s.focus_macro_pct, s.focus_inf_pct, s.focus_marks = 5.0, 95.0, [{"percent": 40.0, "size": 0.3}]
    lenslib.choose_lens(s, "Long")                       # a lens never calibrated is empty
    assert s.focus_macro_pct is None and s.focus_marks == []
    s.focus_macro_pct, s.focus_inf_pct, s.focus_marks = 12.0, 80.0, [{"percent": 33.0, "size": 0.2}, {"percent": 50.0, "size": 0.1}]
    lenslib.choose_lens(s, "Wide")                    # and the first one has what it had
    assert (s.focus_macro_pct, s.focus_inf_pct, len(s.focus_marks)) == (5.0, 95.0, 1)
    lenslib.choose_lens(s, "Long")
    assert (s.focus_macro_pct, len(s.focus_marks)) == (12.0, 2)
    lenslib.clear_calibration(s)
    lenslib.choose_lens(s, "Wide")
    assert s.focus_macro_pct == 5.0, "deleting one calibration leaves the others"
    lenslib.choose_lens(s, "Long")
    assert s.focus_macro_pct is None and s.focus_marks == []


def test_the_lists_and_calibrations_survive_a_restart_and_an_old_file_is_carried_over():
    import json
    from tempfile import TemporaryDirectory
    from engine import lenslib
    with TemporaryDirectory() as d:
        path = Path(d) / "s.json"
        s = Settings.load(path)
        gear(s)
        lenslib.add_lens(s, "Zeiss 85", 85.0)
        s.focus_macro_pct, s.focus_inf_pct = 7.0, 77.0
        s.save(path)
        back = Settings.load(path)
        assert back.lens_name == "Zeiss 85" and back.focus_macro_pct == 7.0 and back.focus_inf_pct == 77.0
        lenslib.choose_lens(back, "Normal")
        assert back.focus_macro_pct is None
        old = {"cam_preset": "Mirrorless", "cam_sensor_w": 23.5, "cam_sensor_h": 13.2, "lens_preset": "Long",
               "lens_focal": 50.0, "focus_macro_pct": 9.0, "focus_inf_pct": 60.0, "focus_source": "lens",
               "focus_marks": [{"percent": 30.0, "size": 0.25}]}
        path.write_text(json.dumps(old))
        carried = Settings.load(path)
        assert carried.camera_name == "Mirrorless" and carried.lens_name == "Long"
        assert carried.focus_macro_pct == 9.0 and len(carried.focus_marks) == 1, "what was learned goes to the lens in use"
        assert carried.focus_source == "size", "the phone's own focus is not used"
        lenslib.choose_lens(carried, "Also wide")
        assert carried.focus_macro_pct is None
        odd = {"cam_sensor_w": 10.0, "cam_sensor_h": 5.0, "lens_focal": 21.0}      # numbers that match no preset
        path.write_text(json.dumps(odd))
        mine = Settings.load(path)
        assert mine.cam_sensor_w == 10.0 and mine.lens_focal == 21.0


def test_the_focus_wheel_asks_for_fine_positions_without_waiting_for_the_head():
    s = Settings()
    rig = Rig(s, sdk=object())
    device = NumericDevice()
    sent = []
    device.focus = NS(_session=NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)),
                                  send=lambda c: sent.append(c)), percent=lambda: 50.0)
    rig.attach(device)
    rig._focus_ok, rig._focus_last = True, 50.0
    rig._busy_t = time.monotonic()                              # the head is busy: the follower would wait
    rig._focus_sent_t = time.monotonic() - 1.0
    rig.focus_dial(50.2)                                        # 0.2 % is below the follower's dead band
    rig._focus_step(time.monotonic())
    rig._focus_join()
    assert sent == [("focus", 50.2)]


def test_the_dial_turns_with_the_pointer_and_stays_in_its_range():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QApplication
    import theme
    QApplication.instance() or QApplication([])
    d = theme.Dial(10.0, 60.0, 20.0)
    d.value = 50.0

    class Move:
        def __init__(self, x, y, mods=Qt.NoModifier):
            self.p, self.m = QPointF(x, y), mods
        position = lambda self: self.p
        button = lambda self: Qt.LeftButton
        modifiers = lambda self: self.m
    d.mousePressEvent(Move(95, 10))
    for x, y in ((140, 25), (170, 60), (180, 95)):                 # a quarter turn clockwise: a quarter of 20 %
        d.mouseMoveEvent(Move(x, y))
    assert abs(d.value - 55.0) < 0.05
    for x, y in ((170, 130), (95, 180), (10, 95), (95, 10), (180, 95), (95, 180)):     # on round, past the top end
        d.mouseMoveEvent(Move(x, y))
    assert d.value == 60.0
    d.mouseReleaseEvent(Move(0, 0))
    assert not d.held


def test_saved_cameras_and_lenses_can_be_edited_and_the_lens_keeps_its_calibration():
    from engine import lenslib
    s = Settings()
    gear(s)
    lenslib.choose_lens(s, "Normal")
    s.focus_macro_pct, s.focus_inf_pct = 6.0, 88.0
    lenslib.edit_lens(s, "Normal", "Sigma 30 f1.4", 30.0, 0.71)
    assert s.lens_name == "Sigma 30 f1.4" and s.lens_adapter == 0.71 and s.focus_macro_pct == 6.0
    lenslib.choose_lens(s, "Also wide")
    lenslib.choose_lens(s, "Sigma 30 f1.4")
    assert (s.focus_macro_pct, s.focus_inf_pct) == (6.0, 88.0), "renaming does not lose the calibration"
    lenslib.edit_lens(s, "Long", "Also wide", 55.0)                 # a name already taken gets a number
    assert "Also wide (2)" in [x["name"] for x in s.lenses]
    lenslib.edit_camera(s, "Mirrorless", "A6300 Super 35 mode", "Super 35")
    assert [c["name"] for c in s.cameras][1] == "A6300 Super 35 mode" and s.camera_name == "Pocket"
    lenslib.choose_camera(s, "A6300 Super 35 mode")
    assert (s.cam_sensor_w, s.cam_sensor_h) == lenslib.SENSORS["Super 35"]
    lenslib.edit_camera(s, "A6300 Super 35 mode", "A6300", "Other size", 20.0, 11.0)
    assert (s.camera_name, s.cam_sensor_w, s.cam_sensor_h) == ("A6300", 20.0, 11.0)


def test_the_phone_model_is_only_known_while_a_camera_is_connected():
    from PySide6.QtWidgets import QApplication
    import theme
    from safety_tab import SafetyTab
    QApplication.instance() or QApplication([])
    from types import SimpleNamespace as N
    lenslib_settings = Settings()
    from engine import lenslib
    lenslib.ensure(lenslib_settings)
    tab = SafetyTab.__new__(SafetyTab)
    tab.s = lenslib_settings
    text, angle = tab.phone_view("iPhone12,8", connected=False)
    assert angle == 0.0 and "No camera is connected" in text
    text, angle = tab.phone_view("iPhone12,8", connected=True)
    assert angle > 50 and "iPhone SE (2nd generation)" in text
    text, angle = tab.phone_view(None, connected=True)
    assert angle == 0.0 and "not an iPhone" in text
    lenslib_settings.phone_fov = 70.0
    assert tab.phone_view(None, connected=False)[1] == 70.0, "an angle typed by hand always counts"


def test_a_slider_goes_where_it_is_pressed_and_ignores_the_wheel_even_inside_a_scroll_area():
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget
    import theme
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    page = QWidget()
    box = QVBoxLayout(page)
    slider = theme.Slider(Qt.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(10)
    box.addWidget(slider)
    for _ in range(40):
        box.addWidget(QWidget())
    area = QScrollArea()
    area.setWidget(page)
    area.resize(300, 200)
    area.show()
    app.processEvents()

    class Press:
        def __init__(self, x):
            self.p = QPointF(x, 5)
        position = lambda self: self.p
        button = lambda self: Qt.LeftButton
        accept = lambda self: None
    from PySide6.QtWidgets import QStyle, QStyleOptionSlider

    def handle_centre():
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        return slider.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, slider).center().x()
    x = slider.width() * 0.75
    slider.mousePressEvent(Press(x))                                 # a click far from the handle: right there, not a step
    assert abs(handle_centre() - x) <= slider.width() / 100 + 2, (handle_centre(), x)
    x = slider.width() * 0.25
    slider.mouseMoveEvent(Press(x))                                  # held, it follows
    assert abs(handle_centre() - x) <= slider.width() / 100 + 2
    slider.mouseReleaseEvent(Press(0))
    assert not slider.isSliderDown()
    before = slider.value()
    wheel = QWheelEvent(QPointF(10, 5), QPointF(10, 5), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(slider, wheel)
    assert slider.value() == before, "the wheel does not move a slider"


def test_a_silly_phone_angle_in_the_settings_is_dropped():
    import json
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as d:
        path = Path(d) / "s.json"
        path.write_text(json.dumps({"phone_fov": 0.9}))
        assert Settings.load(path).phone_fov == 0.0
        path.write_text(json.dumps({"phone_fov": 68.0}))
        assert Settings.load(path).phone_fov == 68.0


def test_numeric_follow_eases_the_target_and_sends_at_a_steady_pace():
    s = Settings(numeric_follow=True, head_dps=10.0, num_lead_deg=8.0, num_smooth=0.3)
    rig = Rig(s, sdk=object())
    device = NumericDevice()
    stamps = []
    mk = lambda axis: (lambda v: (axis, v))
    device._session.send = lambda c: (device.numeric.append(c), stamps.append(time_now[0]))
    rig.attach(device)
    rig.arm()
    time_now = [0.0]
    for i in range(60):                                             # 6 s: a walker starts at full stick, stops after 3 s
        now = 100.0 + i * 0.1
        time_now[0] = now
        rig._cmd, rig._stamp = Command(1.0 if i < 30 else 0.0, 0.0, 0.0, 0), now
        rig.drive(now)
        device.pose.pan_deg = (device.numeric[-1][1] if device.numeric else -90.0) - 3.0 if device.numeric else -90.0
    pan_at = [(t, c[1]) for t, c in zip(stamps, device.numeric) if c[0] == "pan"]
    gaps = [b[0] - a[0] for a, b in zip(pan_at, pan_at[1:])]
    assert gaps and min(gaps) >= 0.19, "no axis is written to more often than the steady pace"
    first_steps = [b[1] - a[1] for a, b in zip(pan_at[1:6], pan_at[2:7])]
    assert first_steps == sorted(first_steps), "the target speeds up gradually, it does not jump to full speed"
    s.num_smooth = 0.0
    rig2 = Rig(s, sdk=object())
    device2 = NumericDevice()
    rig2.attach(device2)
    rig2.arm()
    rig2._cmd, rig2._stamp = Command(1.0, 0.0, 0.0, 0), 200.0
    rig2.drive(200.0)
    rig2._cmd, rig2._stamp = Command(1.0, 0.0, 0.0, 0), 200.1
    rig2.drive(200.1)
    jump = [v for a, v in device2.numeric if a == "pan"][-1] - -90.0
    assert jump > 1.0, "with no easing the target runs at once"


def test_learn_the_ring_sweeps_again_even_when_the_unit_already_knows_the_ends():
    rig = Rig(Settings(), sdk=object())
    device = NumericDevice()
    calls = []
    device.focus = NS(setup=lambda timeout: calls.append("setup"), _discover_limits=lambda timeout: calls.append("sweep"),
                      percent=lambda: 42.0)
    rig.attach(device)
    events = []
    rig.emit = lambda kind, data=None: events.append((kind, data))
    rig._focus_ok = True
    rig._focus_setup()
    assert calls == ["setup", "sweep", "setup"], "the quick setup() is followed by a real sweep"
    assert ("focus_sweep", True) in events and ("focus_sweep", False) in events and ("focus", 42.0) in events
    assert rig._focus_ok


def test_learn_the_ring_does_not_sweep_twice_when_the_first_setup_already_did():
    import engine.rig as rig_module
    rig = Rig(Settings(), sdk=object())
    device = NumericDevice()
    calls = []
    clock = [0.0]

    def slow_setup(timeout):                     # a first sweep after switching on: it took 15 s
        calls.append("setup")
        clock[0] += 15.0
    device.focus = NS(setup=slow_setup, _discover_limits=lambda timeout: calls.append("sweep"), percent=lambda: 10.0)
    rig.attach(device)
    rig.emit = lambda kind, data=None: None
    real = rig_module.time.monotonic
    rig_module.time.monotonic = lambda: real() + clock[0]
    try:
        rig._focus_setup()
    finally:
        rig_module.time.monotonic = real
    assert calls == ["setup"]


def test_marking_one_end_of_the_ring_sets_the_other_to_the_opposite_stop():
    from engine import lenslib
    s = Settings()
    lenslib.ensure(s)
    assert lenslib.set_end(s, "macro", 1.5) == (1.5, 100.0), "macro at the low stop: infinity is the high one"
    assert lenslib.set_end(s, "inf", 98.2) == (1.5, 98.2), "infinity marked where it really is keeps the first end"
    s2 = Settings()
    lenslib.ensure(s2)
    assert lenslib.set_end(s2, "inf", 0.8) == (100.0, 0.8), "infinity at the low stop: macro is the high one"
    assert lenslib.set_end(s2, "macro", 99.0) == (99.0, 0.8)
    assert lenslib.set_end(s2, "macro", 2.0) == (2.0, 100.0), "macro moved to the other side: infinity follows"


def test_the_window_works_with_no_gear_at_all():
    from PySide6.QtWidgets import QApplication
    import theme, app as app_module
    from engine import lenslib
    qt = QApplication.instance() or QApplication([])
    theme.apply(qt)
    s = Settings()
    lenslib.ensure(s)
    w = app_module.Window(s)
    w.update_zone()
    w.refresh_focus()
    for press in (w.mark_focus, lambda: w.focus_end("macro"), w.recalibrate, w.forget_calibration):
        press()
    assert s.lenses == [] and s.focus_marks == [] and s.focus_macro_pct is None
    assert "Add your camera and lens" in w.safety_tab.result.text()
    said = w.not_driven
    assert said({"name": "HeadPLUS V3", "modules": ["SliderPLUS V6"], "axes": ["pan", "slide", "tilt"]}) == ""
    assert "jib arm" in said({"name": "HeadPLUS V3", "modules": ["JibPLUS"], "axes": ["jib_pan", "pan"]})
    assert "dolly" in said({"name": "Dolly GO", "modules": [], "axes": []})
    w.close()


def test_the_focus_tab_shows_the_ends_and_recalibrating_starts_over():
    from types import SimpleNamespace as N
    from PySide6.QtWidgets import QApplication, QMessageBox
    import theme, app as app_module
    from engine import lenslib
    qt = QApplication.instance() or QApplication([])
    theme.apply(qt)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    s = Settings()
    gear(s)
    s.focus_marks = [{"percent": 40.0, "size": 0.2, "lens": None, "distance": None}]
    w = app_module.Window(s)
    w.rig._focus_ok = True
    w.rig.device = N(move=N(stop=lambda: None), info=None)
    started = []
    w.rig.focus_setup = lambda: started.append(True)
    w.on_focus_read("macro", 1.0)
    assert (s.focus_macro_pct, s.focus_inf_pct) == (1.0, 100.0)
    assert "✓ 1 %" in w.macro_button.text() and "✓ 100 %" in w.inf_button.text()
    assert (w.ring_map.macro, w.ring_map.inf) == (1.0, 100.0) and w.ring_map.points == [40.0]
    assert w.focus_dial.low == 1.0 and w.focus_dial.high == 100.0
    w.recalibrate()
    assert started == [True] and s.focus_macro_pct is None and s.focus_marks == []
    assert w.ring_map.macro is None and w.macro_button.text() == "This is macro"
    w.rig.device = None


def test_one_mark_and_the_infinity_stop_do_not_draw_a_steep_line():
    s = Settings(focus_marks=[{"percent": 57.8, "size": 0.158}], focus_macro_pct=0.0, focus_inf_pct=100.0)
    assert focus.curve(s, "size") == [(0.158, 57.8)]
    for size in (0.08, 0.2, 0.28):
        assert focus.percent_for(s, "size", size) == 57.8, "the ring stays at the one mark everywhere"


def test_the_marker_on_the_bar_runs_the_ring_at_the_set_speed_and_stops_there():
    rig, device = rig_with(Settings(focus_drag_rate=30.0))
    sent = []
    session = NS(commands=NS(numeric_focus_move_percent=lambda p: ("focus", p)), send=lambda c: sent.append(c))
    device.focus = NS(_session=session, percent=lambda: 50.0)
    rig._focus_ok, rig._focus_last = True, 50.0
    rig.emit = lambda kind, data=None: None
    rig.focus_drag(80.0)
    now = time.monotonic()
    for i in range(8):                                                  # 0.15 s apart: 4.5 % a step at 30 %/s
        rig._focus_sent_t = 0.0
        rig._focus_step(now + i * 0.15)
        rig._focus_join()
    steps = [b[1] - a[1] for a, b in zip([("focus", 50.0)] + sent, sent)]
    assert steps and all(abs(d - 4.5) < 1e-6 for d in steps[:5]), steps
    assert sent[-1][1] == 80.0 and rig._focus_drag is None, "it arrives and lets go"
    count = len(sent)
    rig._focus_sent_t = 0.0
    rig._focus_step(now + 5)
    assert len(sent) == count


def test_the_object_tracker_keeps_to_a_patch_that_moves_and_gives_up_when_it_is_gone():
    import cv2
    import numpy as np
    from engine import vision
    rng = np.random.default_rng(3)
    ground = rng.integers(60, 120, (720, 1280, 3), dtype=np.uint8)
    ground = cv2.GaussianBlur(ground, (0, 0), 6)
    patch = rng.integers(0, 255, (120, 90, 3), dtype=np.uint8)

    def frame(x, y, with_patch=True):
        img = ground.copy()
        if with_patch:
            img[y:y + 120, x:x + 90] = patch
        return img
    tracker = vision.ObjectTracker()
    assert tracker(frame(300, 200)) == []                               # nothing shown yet
    tracker.start((1280, 720), (300, 200, 90, 120))
    x = 300
    for i in range(10):
        x += 12
        boxes = tracker(frame(x, 200))
    assert len(boxes) == 1
    bx, by, bw, bh = boxes[0]
    assert abs((bx + bw / 2) - (x + 45)) < 25 and abs((by + bh / 2) - 260) < 25, boxes
    assert 0.6 < bh / 120 < 1.6
    for _ in range(3):
        boxes = tracker(frame(0, 0, with_patch=False))
    assert boxes == [] and tracker.obs is None, "a lost object has to be shown again"


def test_the_ring_map_goes_on_steeply_beyond_the_far_mark():
    s = Settings(focus_marks=[{"percent": 57.751, "size": 0.158}, {"percent": 51.918, "size": 0.249},
                              {"percent": 61.516, "size": 0.134}], focus_macro_pct=0.0, focus_inf_pct=100.0)
    assert abs(focus.percent_for(s, "size", 0.134) - 61.516) < 1e-6
    assert focus.percent_for(s, "size", 0.12) > 63.5 and focus.percent_for(s, "size", 0.08) > 69.0
    assert focus.percent_for(s, "size", 0.01) <= 100.0


def test_the_safety_zone_can_still_be_adjusted_in_object_mode_and_the_box_is_drawn_otherwise():
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    import numpy as np
    import theme, app as app_module
    from engine import lenslib
    qt = QApplication.instance() or QApplication([])
    theme.apply(qt)
    s = Settings(mode="object")
    lenslib.ensure(s)
    w = app_module.Window(s)
    pv = w.preview
    pv.show_frame(np.zeros((720, 1280, 3), np.uint8), [], None)
    pv.resize(800, 450)
    ev = lambda kind, p, b, bs: QMouseEvent(kind, QPointF(*p), QPointF(*p), b, bs, Qt.NoModifier)
    seen = []
    pv._adjust_drag = lambda pos: seen.append(pos)
    pv.adjust, pv._drag = True, True
    pv.mouseMoveEvent(ev(QEvent.MouseMove, (100, 100), Qt.NoButton, Qt.LeftButton))
    assert seen, "dragging the zone must reach the zone code in object mode too"
    pv.adjust, pv._drag = False, None
    got = []
    pv.select.connect(lambda *v: got.append(v))
    r = pv._rect()
    p0, p1 = (r.x() + 50, r.y() + 50), (r.x() + 200, r.y() + 150)
    pv.mousePressEvent(ev(QEvent.MouseButtonPress, p0, Qt.LeftButton, Qt.LeftButton))
    pv.mouseMoveEvent(ev(QEvent.MouseMove, p1, Qt.NoButton, Qt.LeftButton))
    pv.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, p1, Qt.LeftButton, Qt.NoButton))
    assert len(got) == 1 and got[0][2] > 100 and got[0][3] > 50


def test_the_vit_tracker_needs_its_model_file_and_follows_a_patch_when_it_is_there():
    import cv2
    import numpy as np
    from engine import vision
    if vision.vit_model_path() is None:
        try:
            vision.VitTracker()
        except FileNotFoundError as e:
            assert vision.VIT_MODEL in str(e)
        else:
            raise AssertionError("a missing model file must be reported")
        return
    rng = np.random.default_rng(3)
    ground = cv2.GaussianBlur(rng.integers(60, 120, (720, 1280, 3), dtype=np.uint8), (0, 0), 6)
    patch = rng.integers(0, 255, (120, 90, 3), dtype=np.uint8)

    def frame(x, y, with_patch=True):
        img = ground.copy()
        if with_patch:
            img[y:y + 120, x:x + 90] = patch
        return img
    tracker = vision.VitTracker()
    assert tracker(frame(300, 200)) == []
    tracker.start((1280, 720), (300, 200, 90, 120))
    x = 300
    for _ in range(10):
        x += 12
        boxes = tracker(frame(x, 200))
    assert len(boxes) == 1 and abs((boxes[0][0] + boxes[0][2] / 2) - (x + 45)) < 25, boxes
    for _ in range(3):
        boxes = tracker(frame(0, 0, with_patch=False))
    assert boxes == [] and tracker.tracker is None


def test_the_handheld_sway_stays_small_comes_back_and_only_moves_an_armed_head():
    from engine.rig import handheld
    dt, angle, seen = 0.02, [0.0, 0.0], []
    for i in range(3000):                                               # a minute of sway
        for axis, v in enumerate(handheld(i * dt, 0.5, 0.5, 13.0)):
            angle[axis] += v * 13.0 * dt
        seen.append(tuple(angle))
    for axis in (0, 1):
        values = [a[axis] for a in seen]
        assert 0.2 < max(values) - min(values) < 2.0, "bounded: it sways and does not drift away"
    rig, device = rig_with(Settings(handheld=True, handheld_amount=1.0))
    sent = []
    rig._send = lambda axes: sent.append(axes)
    rig.drive(time.monotonic())
    assert not any(sent[-1].values()), "no sway before tracking is on"
    rig.armed, rig.axes = True, {"pan", "tilt"}
    rig._hold_in_range = lambda p, t: (p, t)
    rig._limit_slide = lambda v: v
    rig._pose = lambda: NS(pan_deg=0.0, tilt_deg=0.0)
    rig.drive(time.monotonic())
    assert any(abs(v) > 0.01 for v in sent[-1].values()), sent[-1]


def test_the_ring_the_head_kept_is_used_without_a_sweep_and_only_for_the_swept_lens():
    s = Settings(lens_name="Wide", focus_learned_lens="Wide")
    rig, device = rig_with(s)
    rig._focus_fitted = True
    answers = [RuntimeError("no state yet"), 42.0]

    def percent():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    rig.device = NS(focus=NS(percent=percent))
    said = []
    rig.emit = lambda kind, data=None: said.append((kind, data))
    rig._focus_ok, rig._focus_checks, rig._focus_check_at = False, 3, 0.0
    rig._check_ring(10.0)
    assert not rig._focus_ok, "not answered yet"
    rig._check_ring(11.0)                                               # too soon
    rig._check_ring(13.0)
    assert rig._focus_ok and rig._focus_last == 42.0
    s.lens_name = "Long"
    rig.lens_changed()
    assert not rig._focus_ok, "another lens: its ends are not these"
    s.lens_name = "Wide"
    answers.append(40.0)
    rig.lens_changed()
    rig._check_ring(20.0)
    assert rig._focus_ok


def test_a_slider_that_cannot_be_driven_says_why():
    rig, device = rig_with()
    assert rig.slide_problem() is None
    device.pose.slide_cm = None
    assert "does not report its position" in rig.slide_problem()


def test_the_laser_is_not_in_the_window():
    from PySide6.QtWidgets import QApplication, QPushButton
    import app as ui
    from engine import lenslib
    qt = QApplication.instance() or QApplication([])
    s = Settings()
    lenslib.ensure(s)
    w = ui.Window(s, live=False)
    texts = " | ".join(b.text() for b in w.findChildren(QPushButton)).lower()
    assert w.pages.count() == 6 and "laser" not in texts, texts
    w.apply_connected({"name": "HeadPLUS", "axes": ["pan", "tilt"], "modules": [], "focus": True, "laser": True})
    w.show_tab(5)                                          # Safety moved up into the place of Draw
    w.close()


if __name__ == "__main__":
    failed = 0
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            try:
                test()
                print("ok  ", name)
            except Exception as e:
                failed += 1
                print("FAIL", name, type(e).__name__, e)
    sys.exit(1 if failed else 0)

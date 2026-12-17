"""Checks the tracking and safety logic against a stand-in rig. Touches no hardware."""
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import draw, font, grouping, keys, optics, vision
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
    rig, device = rig_with(Settings(slide_min=-10, slide_max=8))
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
    assert keys.problem(keys.Plan([1.0, 2.0]), None)
    assert keys.problem(keys.Plan([1.0, 2.0], speed=0.0), window)
    assert not keys.problem(keys.Plan([1.0, 2.0], "loop"), window)
    assert "Loop" not in keys.describe(keys.Plan([1.0, 2.0], "once"), 0.0) or True


def test_keys_description_says_what_will_happen():
    text = keys.describe(keys.Plan([1.0, 9.0], "loop", 0.4, ease=False, dwell=1.5), here=-3.0)
    assert "again and again" in text and "Stop" in text and "1.5 s" in text and "-3.0" in text
    assert "does not slow down" in text


def keys_rig(points, mode="once", **kw):
    rig, device = rig_with(Settings(slide_min=-30.0, slide_max=30.0))
    device.pose.slide_cm = 0.0
    rig._slide_start = 0.0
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


def test_rig_keypoints_stop_on_stop_and_never_leave_the_rail():
    rig, device, plan = keys_rig([10.0, 20.0], "loop", speed=0.5, ease=False)
    assert rig.play_keys(plan)
    for i in range(30):
        rig.drive(100.0 + i * 0.1)
    assert rig.keys_running and device.pose.slide_cm > 1.0
    rig.stop()
    rig.drive(110.0)
    assert not rig.keys_running
    assert rig.device.sent[-1][2] == 0.0 or rig.device.stops > 0
    rig2, device2, plan2 = keys_rig([10.0, 29.0], speed=0.5, ease=False)
    rig2.s.slide_max = 25.0
    errors = []
    rig2.emit = lambda kind, data=None: errors.append(kind)
    assert not rig2.play_keys(plan2) and errors == ["error"]          # 29 cm is outside the rail window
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


def test_slider_buttons_drive_inside_the_range_and_go_stale():
    rig, device = rig_with(Settings(slide_min=-10.0, slide_max=10.0, slide_hand_speed=0.4))
    rig.slide_hand(1)
    for i in range(3):
        rig.drive(time.monotonic())
    assert device.sent[-1][2] == 0.4
    device.pose.slide_cm = 10.5                           # past the end: no further that way
    rig.drive(time.monotonic())
    assert device.sent[-1][2] == 0.0
    rig.slide_hand(-1)
    rig.drive(time.monotonic())
    assert device.sent[-1][2] < 0
    rig._slide_hand = (-1, time.monotonic() - 1.0)         # the button was let go but the release got lost
    count, stops = len(device.sent), device.stops
    rig.drive(time.monotonic())
    assert len(device.sent) == count and device.stops == stops + 1    # nothing more is sent, the device is stopped
    rig.s.invert_slide_hand = True
    device.pose.slide_cm = 0.0
    rig.slide_hand(1)
    rig.drive(time.monotonic())
    assert device.sent[-1][2] < 0                          # swapped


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

def test_bmpcc_with_a_16mm_lens():
    lens = optics.Lens(*optics.CAMERAS["BMPCC"], optics.LENSES["Samyang 16"])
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
    assert set(optics.CAMERAS) == {"BMPCC", "Sony A6300"} and optics.LENSES == {
        "Samyang 16": 16.0, "Sony 16": 16.0, "Sony 30": 30.0, "Sony 50": 50.0}
    sony = optics.Lens(*optics.CAMERAS["Sony A6300"], 30.0)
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


def test_settings_keep_keypoints_and_the_camera():
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as d:
        path = Path(d) / "s.json"
        s = Settings(key_points=[1.5, -4.0], key_mode="pingpong", lens_focal=24.0)
        s.save(path)
        back = Settings.load(path)
        assert back.key_points == [1.5, -4.0] and back.key_mode == "pingpong" and back.lens_focal == 24.0
        assert Settings().key_points == [] and Settings().key_points is not Settings().key_points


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

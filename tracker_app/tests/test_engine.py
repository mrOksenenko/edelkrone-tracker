"""Checks the tracking and safety logic against a stand-in rig. Touches no hardware."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import vision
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

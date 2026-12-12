"""Laser on -> measure distance and learn target into slot 0 (P1) -> read status -> ABORT/disengage.
Uses the SDK's internal 'learn' command; not a public API. Does not drive pan/tilt. Overwrites target slot P1.
Stop: Ctrl+C or the stop button on the device."""
import time
from contextlib import suppress

import edelkrone
from edelkrone.protocol._generated.head_module import LibHeadModuleMk2TargetLearnArgument as Learn

SLOT = 0
device = edelkrone.connect(mac="4C:11:AE:7A:68:94")
session = device.point._session

def status():
    with suppress(Exception):
        device.refresh()
    return session.state.general_status

def snap(tag):
    st = status()
    print(f"{tag:9s} state={st.state}  ui={st.ui_state}  focus_distance_cm={st.current_focus_distance_cm}  "
          f"target_valid={list(st.target_valid)}  pan={device.status.pose.pan_deg}  tilt={device.status.pose.tilt_deg}", flush=True)

def send(arg):
    session.send(session.commands.point.learn(SLOT, arg))
    print(f"sent {arg.name}", flush=True)

try:
    snap("before")
    send(Learn.LASER_ON)
    time.sleep(2.0)
    snap("laser")
    send(Learn.MEASURE_WITH_LASER_AND_LEARN)
    for _ in range(8):
        time.sleep(1.0)
        snap("measure")
    st = status()
    extra = {n: getattr(st, n) for n in dir(st) if not n.startswith("_") and any(k in n for k in ("dist", "target", "laser", "focus")) and not callable(getattr(st, n))}
    print("related fields:", extra, flush=True)
finally:
    with suppress(Exception):
        send(Learn.ABORT)
    time.sleep(1.0)
    with suppress(Exception):
        if status().state != 0:
            session.send(session.commands.point.disengage())
            print("sent disengage", flush=True)
        time.sleep(1.0)
        snap("after")
    device.move.stop()
    device.disconnect()

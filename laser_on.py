"""Turns the head's range laser on for 10 s using the SDK's own internal 'learn' command (LASER_ON), then ABORT.
Not a public API: the laser is part of the app's target-learning flow. Moves no motor.
Stop: Ctrl+C or the stop button on the device. ABORT is always sent at the end."""
import time
from contextlib import suppress

import edelkrone
from edelkrone.protocol._generated.head_module import LibHeadModuleMk2TargetLearnArgument as Learn

SLOT = 0
SECONDS = 10.0

device = edelkrone.connect(mac="4C:11:AE:7A:68:94")
session = device.point._session

def snap(tag):
    with suppress(Exception):
        device.refresh()
    st = session.state.general_status
    print(f"{tag:8s} state={st.state}  ui={st.ui_state}  focus_distance_cm={st.current_focus_distance_cm}  pan={device.status.pose.pan_deg}  tilt={device.status.pose.tilt_deg}", flush=True)

try:
    snap("before")
    session.send(session.commands.point.learn(SLOT, Learn.LASER_ON))
    print("LASER_ON sent", flush=True)
    end = time.monotonic() + SECONDS
    while time.monotonic() < end:
        time.sleep(1.0)
        snap("laser")
finally:
    with suppress(Exception):
        session.send(session.commands.point.learn(SLOT, Learn.ABORT))
        print("ABORT sent (laser off)", flush=True)
    time.sleep(1.0)
    with suppress(Exception):
        snap("after")
    device.move.stop()
    device.disconnect()

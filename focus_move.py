"""Learns the lens ends (one sweep, 10-25 s, first time after power-on), then moves focus by 20 percentage points of lens travel.
Moves the focus motor. Stop: Ctrl+C in this terminal or the stop button on the device. Does not return to the start."""
import edelkrone

MAC = "4C:11:AE:7A:68:94"
STEP = 20.0

device = edelkrone.connect(mac=MAC)
try:
    print("focus setup (lens sweep, 10-25 s if not learned yet) ...")
    device.focus.setup(timeout=120.0)
    p0 = device.focus.percent()
    target = p0 + STEP if p0 + STEP <= 100.0 else p0 - STEP
    print(f"focus now {p0:.1f} % -> target {target:.1f} %")
    reached = device.focus.move_to_percent(target)
    print(f"focus now {reached:.1f} %  (asked {target:.1f} %)")
finally:
    device.move.stop()
    device.disconnect()

"""Turns the HeadONE pan axis by +90 degrees from where it is now, then stops.

Moves the head. Run only after the owner has confirmed the motion.
Stop at any time: Ctrl+C in this terminal, or the stop button on the device.
"""
import edelkrone

DELTA_DEG = 90.0
MAC = "80:7D:3A:F1:E4:88"

device = edelkrone.connect(mac=MAC)
try:
    device.refresh()
    start = device.status.pose.pan_deg
    if start is None:
        raise SystemExit("Pan position is not available (head not calibrated?). Nothing moved.")
    target = start + DELTA_DEG
    print(f"pan now {start:.2f} deg -> target {target:.2f} deg")
    device.move.to(pan_deg=target)
    device.move.wait_until_idle(timeout=30.0)
    device.refresh()
    print(f"pan now {device.status.pose.pan_deg:.2f} deg")
finally:
    device.move.stop()
    device.disconnect()

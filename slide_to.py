"""Moves ONLY the slider to the position given in cm (inside the measured working range). Stop: Ctrl+C or device button."""
import sys, time
import edelkrone

target = float(sys.argv[1])
if not -29.2 <= target <= 27.6:
    raise SystemExit("Outside the measured range. Nothing moved.")
device = edelkrone.connect(mac="4C:11:AE:7A:68:94")
try:
    if "SLIDE" not in [a.name for a in device.info.axes]:
        raise SystemExit("Slider is not in the group. Nothing moved.")
    device.poll_position()
    time.sleep(1.0)
    device.refresh()
    print(f"slide {device.status.pose.slide_cm:.1f} cm -> {target:.1f} cm", flush=True)
    device.move.to(slide_cm=target)
    done = device.move.wait_until_idle(timeout=60.0)
    time.sleep(0.5)
    device.refresh()
    print(f"now {device.status.pose.slide_cm:.1f} cm (idle: {done})", flush=True)
finally:
    device.move.stop()
    device.disconnect()

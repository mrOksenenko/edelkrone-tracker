"""Moves ONLY the slider +3 cm, waits 2 s, returns. Stop: Ctrl+C or the button on the device."""
import time
import edelkrone

device = edelkrone.connect(mac="4C:11:AE:7A:68:94")
try:
    axes = [a.name for a in device.info.axes]
    print("layout", device.info.layout, "axes", axes)
    if "SLIDE" not in axes:
        raise SystemExit("Slider is not in the group. Nothing moved.")
    device.poll_position()
    time.sleep(1.0)
    device.refresh()
    if device.status.activity.name != "IDLE":
        raise SystemExit(f"Not idle ({device.status.activity.name}). Nothing moved.")
    start = device.status.pose.slide_cm
    for target in (start + 3.0, start):
        print(f"slide {device.status.pose.slide_cm:.1f} cm -> {target:.1f} cm", flush=True)
        device.move.to(slide_cm=target)
        done = device.move.wait_until_idle(timeout=30.0)
        time.sleep(0.5)
        device.refresh()
        print(f"now {device.status.pose.slide_cm:.1f} cm (idle: {done})", flush=True)
        if abs(device.status.pose.slide_cm - target) > 1.0:
            raise SystemExit("Did not reach the target; not continuing.")
        time.sleep(2.0)
finally:
    device.move.stop()
    device.disconnect()

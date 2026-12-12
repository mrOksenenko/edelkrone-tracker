"""Read-only: connects to the head, asks the focus motor where it is. Moves NOTHING (never calls focus.setup())."""
import edelkrone

MAC = "4C:11:AE:7A:68:94"
device = edelkrone.connect(mac=MAC)
try:
    device.refresh()
    s = device.status
    print("device        ", device.info.name, device.info.firmware)
    print("axes          ", [a.name for a in device.info.axes])
    print("has focus mtr ", s.has_focus_motor)
    print("pan/tilt deg  ", s.pose.pan_deg, s.pose.tilt_deg)
    print("focus_cm      ", s.pose.focus_cm)
    try:
        print("focus percent ", device.focus.percent())
    except Exception as e:
        print("focus percent  not available:", type(e).__name__, getattr(e, "reason", e))
    print("shutter_duration", end=" ")
    try:
        print(device.settings.shutter_duration)
    except Exception as e:
        print("n/a", type(e).__name__)
finally:
    device.move.stop()
    device.disconnect()

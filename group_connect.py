"""Joins the Motor Module (slider) to the HeadPLUS as one layout and prints what the group can do.
Sends no movement command. Do not switch modules off afterwards: the layout would dissolve."""
import edelkrone

HEAD = "4C:11:AE:7A:68:94"
MOTOR = "3C:71:BF:15:E3:00"

device = edelkrone.connect(mac=HEAD, with_modules=[MOTOR])
try:
    device.refresh()
    print(device.info)
    print("axes        ", [a.name for a in device.info.axes])
    print("capabilities", [c.name for c in device.info.capabilities])
    s = device.status
    print("pose        ", s.pose)
    print("slide_fraction", s.slide_fraction, " calibrated", s.is_calibrated, " focus motor", s.has_focus_motor,
          " modules responding", s.modules_responding, " battery", s.battery_percent, " activity", s.activity)
finally:
    device.disconnect()

"""The user's cameras and lenses, and the focus calibration that belongs to each lens.

Cameras are a name and the size of the part of the sensor used for video. Lenses are a name, the focal
length written on the lens and (rarely) an adapter factor. A lens also keeps its focus calibration: the
ring positions of macro and infinity and the subjects marked in focus. The settings hold a working copy
of the chosen lens's calibration (`focus_marks`, `focus_macro_pct`, `focus_inf_pct`) that the focus code
reads; this module copies it into the lens when the lens is left or the settings are saved, and out of the
lens when it is chosen.
"""
from __future__ import annotations

import copy

# Size of the part of the sensor used for 16:9 video, mm, for the usual sensor formats.
SENSORS = {
    "Micro 4/3": (17.3, 9.73),
    "Super 35": (24.89, 14.0),
    "APS-C": (23.5, 13.2),
    "Full frame": (36.0, 20.25),
}
CUSTOM_SENSOR = "Other size"

DEFAULT_CAMERAS = [
    {"name": "BMPCC", "sensor": CUSTOM_SENSOR, "w": 12.48, "h": 7.02},      # the original Pocket Cinema Camera
    {"name": "Sony A6300", "sensor": "APS-C", "w": 23.5, "h": 13.2},
]
DEFAULT_LENSES = [
    {"name": "Samyang 16", "focal": 16.0},
    {"name": "Sony 16", "focal": 16.0},
    {"name": "Sony 30", "focal": 30.0},
    {"name": "Sony 50", "focal": 50.0},
]


def _calibration():
    return {"marks": [], "macro": None, "inf": None}


def _fresh(lens: dict) -> dict:
    lens.setdefault("adapter", 1.0)
    lens.setdefault("focus", _calibration())
    return lens


def ensure(s) -> None:
    """Makes the lists and the choices valid; carries an old settings file over to the lists."""
    if not s.cameras:
        s.cameras = copy.deepcopy(DEFAULT_CAMERAS)
        old = getattr(s, "cam_preset", "")
        match = [c for c in s.cameras if c["name"] == old and (c["w"], c["h"]) == (round(s.cam_sensor_w, 2), round(s.cam_sensor_h, 2))]
        if not match and getattr(s, "cam_sensor_w", 0) > 0:             # a hand-made size in an old file
            s.cameras.append({"name": "My camera", "sensor": CUSTOM_SENSOR,
                              "w": s.cam_sensor_w, "h": s.cam_sensor_h})
            match = [s.cameras[-1]]
        s.camera_name = (match or s.cameras)[0]["name"]
    first_time = not s.lenses
    if first_time:
        s.lenses = copy.deepcopy(DEFAULT_LENSES)
        old = getattr(s, "lens_preset", "")
        match = [x for x in s.lenses if x["name"] == old and x["focal"] == s.lens_focal and s.lens_adapter == 1.0]
        if not match and getattr(s, "lens_focal", 0) > 0:
            s.lenses.append({"name": "My lens", "focal": s.lens_focal, "adapter": s.lens_adapter})
            match = [s.lenses[-1]]
        s.lens_name = (match or s.lenses)[0]["name"]
    for lens in s.lenses:
        _fresh(lens)
    if first_time:                                   # what was marked before the lists belongs to the lens in use
        lens = current_lens(s)
        lens["focus"] = {"marks": copy.deepcopy(s.focus_marks), "macro": s.focus_macro_pct, "inf": s.focus_inf_pct}
    if s.camera_name not in [c["name"] for c in s.cameras]:
        s.camera_name = s.cameras[0]["name"]
    if s.lens_name not in [x["name"] for x in s.lenses]:
        s.lens_name = s.lenses[0]["name"]
    apply_camera(s)
    apply_lens(s, load_calibration=first_time is False)


def current_camera(s) -> dict:
    return next(c for c in s.cameras if c["name"] == s.camera_name)


def current_lens(s) -> dict:
    return next(x for x in s.lenses if x["name"] == s.lens_name)


def apply_camera(s) -> None:
    cam = current_camera(s)
    s.cam_sensor_w, s.cam_sensor_h = cam["w"], cam["h"]
    s.cam_preset = cam["name"]


def apply_lens(s, load_calibration: bool = True) -> None:
    lens = current_lens(s)
    s.lens_focal, s.lens_adapter = lens["focal"], lens.get("adapter", 1.0)
    s.lens_preset = lens["name"]
    if load_calibration:
        cal = lens["focus"]
        s.focus_marks = copy.deepcopy(cal["marks"])
        s.focus_macro_pct, s.focus_inf_pct = cal["macro"], cal["inf"]


def store_calibration(s) -> None:
    """Copies the working calibration into the chosen lens."""
    lens = current_lens(s) if s.lenses and s.lens_name in [x["name"] for x in s.lenses] else None
    if lens is not None:
        lens["focus"] = {"marks": copy.deepcopy(s.focus_marks), "macro": s.focus_macro_pct, "inf": s.focus_inf_pct}


def choose_camera(s, name: str) -> None:
    s.camera_name = name
    apply_camera(s)


def choose_lens(s, name: str) -> None:
    store_calibration(s)
    s.lens_name = name
    apply_lens(s)


def unique(names, wanted: str) -> str:
    wanted = wanted.strip() or "Untitled"
    name, n = wanted, 2
    while name in names:
        name, n = f"{wanted} ({n})", n + 1
    return name


def add_camera(s, name: str, sensor: str, w: float | None = None, h: float | None = None) -> dict:
    if sensor in SENSORS:
        w, h = SENSORS[sensor]
    cam = {"name": unique([c["name"] for c in s.cameras], name), "sensor": sensor, "w": float(w), "h": float(h)}
    s.cameras.append(cam)
    choose_camera(s, cam["name"])
    return cam


def edit_camera(s, old: str, name: str, sensor: str, w: float | None = None, h: float | None = None) -> dict:
    """Changes a saved camera: its name and its sensor."""
    cam = next(c for c in s.cameras if c["name"] == old)
    if sensor in SENSORS:
        w, h = SENSORS[sensor]
    cam["name"] = unique([c["name"] for c in s.cameras if c is not cam], name)
    cam["sensor"], cam["w"], cam["h"] = sensor, float(w), float(h)
    if s.camera_name == old:
        s.camera_name = cam["name"]
    apply_camera(s)
    return cam


def delete_camera(s, name: str) -> bool:
    if len(s.cameras) <= 1:
        return False
    s.cameras = [c for c in s.cameras if c["name"] != name]
    if s.camera_name == name:
        choose_camera(s, s.cameras[0]["name"])
    return True


def add_lens(s, name: str, focal: float, adapter: float = 1.0) -> dict:
    lens = _fresh({"name": unique([x["name"] for x in s.lenses], name), "focal": float(focal), "adapter": float(adapter)})
    s.lenses.append(lens)
    choose_lens(s, lens["name"])
    return lens


def edit_lens(s, old: str, name: str, focal: float, adapter: float = 1.0) -> dict:
    """Changes a saved lens: its name, focal length and adapter. Its focus calibration stays with it."""
    lens = next(x for x in s.lenses if x["name"] == old)
    store_calibration(s)
    lens["name"] = unique([x["name"] for x in s.lenses if x is not lens], name)
    lens["focal"], lens["adapter"] = float(focal), float(adapter)
    if s.lens_name == old:
        s.lens_name = lens["name"]
    apply_lens(s, load_calibration=False)
    return lens


def delete_lens(s, name: str) -> bool:
    if len(s.lenses) <= 1:
        return False
    was = s.lens_name == name
    s.lenses = [x for x in s.lenses if x["name"] != name]
    if was:
        s.lens_name = s.lenses[0]["name"]
        apply_lens(s)
    return True


def set_end(s, which: str, reading: float) -> tuple[float, float]:
    """Marks one end of the ring (`which` is "macro" or "inf") where the ring is now.

    The motor sweeps the ring against both stops, so a ring has two ends and when one is macro the other is
    infinity: the other end is set to the stop on the far side. Marked afterwards at its own stop, it takes
    the place the ring really read there (the first one is kept, it is already on its own side)."""
    other = "inf" if which == "macro" else "macro"
    have = s.focus_macro_pct if other == "macro" else s.focus_inf_pct
    if have is None or (have < 50.0) == (reading < 50.0):
        have = 0.0 if reading >= 50.0 else 100.0
    if which == "macro":
        s.focus_macro_pct, s.focus_inf_pct = reading, have
    else:
        s.focus_inf_pct, s.focus_macro_pct = reading, have
    return s.focus_macro_pct, s.focus_inf_pct


def clear_calibration(s) -> None:
    """Forgets the calibration of the chosen lens: the ends and every subject marked."""
    s.focus_marks, s.focus_macro_pct, s.focus_inf_pct = [], None, None
    store_calibration(s)


def calibration_of(lens: dict) -> dict:
    return lens.get("focus") or _calibration()


def summary(lens: dict) -> str:
    cal = calibration_of(lens)
    ends = [f"{name} {cal[key]:.0f} %" for name, key in (("macro", "macro"), ("infinity", "inf")) if cal[key] is not None]
    marks = len(cal["marks"])
    parts = [", ".join(ends) if ends else "ends not marked", f"{marks} subject{'s' if marks != 1 else ''} in focus"]
    return "  ·  ".join(parts)

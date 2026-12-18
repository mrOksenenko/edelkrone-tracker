"""Everything the user can change, saved between launches."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

MIN_PHONE_FOV = 5.0      # degrees: no phone camera sees less across the picture
PATH = Path.home() / "Library/Application Support/edelkrone Tracker/settings.json"


@dataclass
class Settings:
    # tracking
    object_tracker: str = "vision"       # "vision" (Apple) | "vit" (OpenCV TrackerVit, needs its model file)
    mode: str = "person"                 # "person" | "face"
    body_point: float = 0.22             # person mode: aim point, fraction of body height from the top
    target_x: float = 0.5                # where in the frame that point is kept (0..1)
    target_y: float = 0.5
    # motion
    max_speed: float = 0.5               # joystick cap, 0..1
    response: float = 1.0                # proportional gain
    damping: float = 0.1                 # derivative gain
    smoothness: float = 0.15             # low-pass time constant on the command, seconds
    deadzone: float = 0.06
    min_speed: float = 0.0
    invert_pan: bool = False
    invert_tilt: bool = False
    swap_axes: bool = False              # the unit reported as pan really tilts
    pan_range: float = 75.0              # degrees from where tracking was switched on
    tilt_range: float = 30.0
    # handheld look, added on top of the tracking
    handheld: bool = False
    handheld_amount: float = 0.5         # degrees: how far the picture sways either way
    handheld_speed: float = 0.5          # Hz: the main sway; the head smooths away anything much above 1 Hz
    # lost target
    search_enabled: bool = True
    follow_time: float = 2.5             # keep turning the way it left
    search_speed: float = 0.2
    search_time: float = 60.0            # then look left and right for this long
    # slider
    slide_follow: bool = True
    slide_speed: float = 0.3
    slide_min_speed: float = 0.08
    slide_deadzone: float = 0.10
    invert_slide: bool = False
    slide_min: float | None = None       # absolute cm; None = +-5 cm around where it was connected
    slide_max: float | None = None
    hand_speed: float = 0.35             # head speed with a manual stick pushed all the way
    slide_hand_speed: float = 0.3        # the slider buttons in the window
    invert_slide_hand: bool = False      # swaps what they do: for a jib, which way is up
    # tracking quality
    frame_in_zone: bool = True           # "position in frame" refers to what the shooting camera records
    focus_marks: list = field(default_factory=list)   # subjects in focus: ring %, size in the picture, phone lens
    focus_inf_pct: float | None = None   # ring position of infinity, marked by hand
    focus_macro_pct: float | None = None  # ring position of the closest focus
    focus_follow: bool = False           # the ring follows the person
    focus_source: str = "size"           # what tells the distance: "size" of the person or the phone's "lens"
    focus_defaults: int = 3              # which defaults of the focus follower were applied to a saved file
    focus_smooth: float = 1.0            # s: smoothing of the target ring position
    focus_deadband: float = 0.5          # percent: smaller changes are not sent
    focus_lead: float = 0.7              # s: the ring is aimed this far ahead, along the trend of the person's size
    focus_learned_lens: str = ""         # the lens the ring was last swept for: only for it is what the head kept used
    focus_drag_rate: float = 30.0        # percent of the ring per second when the marker on the bar is dragged
    focus_max_rate: float = 40.0         # percent per second the target may move at most
    head_model: bool = True              # allow for what the head was already told and has not done yet
    head_dps: float = 13.0               # deg/s the head turns at full command (measured on the HeadPLUS)
    head_delay: float = 0.5              # s from a command to the head moving, as the picture shows it
    head_lag: float = 0.5                # s the head takes to get up to speed
    numeric_follow: bool = False         # drive the head and the slider with absolute targets, not with the stick
    num_delay: float = 0.35              # s from a target to the head moving (numeric follow)
    num_lag: float = 0.4                 # s the head takes to get on to a moving target (numeric follow)
    num_smooth: float = 0.25             # s: the target's speed eases toward the tracker's, so the head does not surge
    num_lead_deg: float = 8.0            # degrees: how far ahead of the head the target may run
    num_lead_cm: float = 3.0             # cm: the same for the slider
    slide_cm_s: float = 4.0              # cm per second the slider is assumed to travel at a full command
    follow_path: float = 0.8             # how much of the subject's own speed the head takes on at once
    lead_time: float = 0.10              # s: aim this far ahead of a moving subject, to make up for the delay
    lag_fix: float = 0.3                 # takes out the steady lag behind a walking subject (0 = off)
    max_accel: float = 10.0              # head acceleration limit, speed per second; 10 = no limit
    lead_room: float = 0.0               # fraction of the frame: space left in the direction of travel
    record_data: bool = True             # write the numbers of every tracking session to a file
    # slider keypoints
    key_points: list[float] = field(default_factory=list)    # cm, in the order of travel
    key_mode: str = "once"               # "once" | "loop" | "pingpong"
    key_speed: float = 0.3               # joystick fraction
    key_ease: bool = True                # slow down into every point
    key_slow_cm: float = 8.0             # length of that slowing
    key_dwell: float = 0.0               # seconds standing at each point
    # safety zone: the shooting camera inside the phone's picture
    zone_on: bool = True
    show_thirds: bool = False            # the rule-of-thirds grid on the preview
    zone_scale: float = 1.0              # the user's correction of the zone's size, 1 = as calculated
    cam_preset: str = "BMPCC"             # "BMPCC" | "Sony A6300" | "Custom"
    cam_sensor_w: float = 12.48          # mm, the part of the sensor used for video
    cam_sensor_h: float = 7.02
    lens_preset: str = "Samyang 16"       # "Samyang 16" | "Sony 16" | "Sony 30" | "Sony 50" | "Custom"
    lens_focal: float = 16.0             # mm
    lens_adapter: float = 1.0            # focal reducer factor, 0.71 for a Speed Booster
    cameras: list = field(default_factory=list)    # the user's cameras: {name, sensor, w, h}; see engine/lenslib.py
    camera_name: str = ""
    lenses: list = field(default_factory=list)     # the user's lenses: {name, focal, adapter, focus: {marks, macro, inf}}
    lens_name: str = ""
    focus_free_wheel: bool = False       # the focus wheel goes past the calibrated ends, to the ends of the motor
    phone_fov: float = 0.0               # degrees across the picture; 0 = from the phone's model
    zone_shift_x: float = 0.0            # parallax: the camera sits beside the phone, % of the picture width
    zone_shift_y: float = 0.0
    # drawing with the laser
    draw_text: str = "A"
    draw_height_cm: float = 30.0         # letter height on the wall
    draw_distance_m: float = 2.0         # head to wall
    draw_speed: float = 0.1              # joystick fraction while drawing
    draw_rate: float = 0.0               # measured degrees per second at full stick; 0 = not yet
    draw_timed: str = ""                 # which drawing draw_seconds was measured on
    draw_seconds: float = 0.0
    # memory
    camera_id: str = ""
    head_mac: str = ""
    module_macs: list[str] = field(default_factory=list)

    def save(self, path: Path = PATH) -> None:
        from engine import lenslib
        lenslib.store_calibration(self)                 # what was learned belongs to the lens in use
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path: Path = PATH) -> "Settings":
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if known.get("focus_defaults", 0) < 3:        # an older file: the steadier follower, and the size of the person
            for key in ("focus_smooth", "focus_deadband", "focus_source"):     # (the phone does not report its focus)
                known.pop(key, None)
        from engine import lenslib
        s = cls(**known)
        s.focus_source = "size"                          # the phone's own focus is not used any more
        if 0 < s.phone_fov < MIN_PHONE_FOV:              # a scrolled-over field, not a camera: use the phone's model
            s.phone_fov = 0.0
        lenslib.ensure(s)
        return s

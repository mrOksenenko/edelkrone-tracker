"""Everything the user can change, saved between launches."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

PATH = Path.home() / "Library/Application Support/edelkrone Tracker/settings.json"


@dataclass
class Settings:
    # tracking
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
    pan_range: float = 75.0              # degrees from where tracking was switched on
    tilt_range: float = 30.0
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
    # memory
    camera_id: str = ""
    head_mac: str = ""
    module_macs: list[str] = field(default_factory=list)

    def save(self, path: Path = PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path: Path = PATH) -> "Settings":
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

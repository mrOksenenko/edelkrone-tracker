"""Field of view: what the shooting camera sees of what the phone sees.

The phone looks at the scene and tracks the person; the real camera next to it has another
sensor and lens, so it sees a smaller (or larger) part of the same picture. The safety zone
is that part, drawn as a rectangle over the phone's preview.

Every number here is geometry: angle = 2·atan(size / (2·focal length)).
Full frame is 36 × 24 mm, its diagonal 43.27 mm; the crop factor is the ratio of diagonals.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

FULL_FRAME_DIAGONAL = math.hypot(36.0, 24.0)

# Sensor area used for 16:9 video, mm.
CUSTOM = "Custom"
CAMERAS = {
    "BMPCC": (12.48, 7.02),               # Blackmagic Pocket Cinema Camera, the original
    "Sony A6300": (23.5, 13.2),           # APS-C, the 16:9 part of the sensor
}
CAMERA_CAPTION = {"BMPCC": "BMPCC", "Sony A6300": "Sony", CUSTOM: "Camera"}
LENSES = {                                # physical focal length, mm
    "Samyang 16": 16.0,
    "Sony 16": 16.0,
    "Sony 30": 30.0,
    "Sony 50": 50.0,
}

# Main camera of the phone: focal length in full-frame terms, for a 4:3 picture.
# The OS does not report the view of a Continuity Camera, so it comes from this table.
# Models not listed fall back to 26 mm, which most iPhones since the XR have.
PHONES = {
    "iPhone8,4": ("iPhone SE (1st generation)", 29.0),
    "iPhone12,8": ("iPhone SE (2nd generation)", 28.0),
    "iPhone14,6": ("iPhone SE (3rd generation)", 28.0),
    "iPhone11,8": ("iPhone XR", 26.0),
    "iPhone11,2": ("iPhone XS", 26.0),
    "iPhone11,6": ("iPhone XS Max", 26.0),
    "iPhone12,1": ("iPhone 11", 26.0),
    "iPhone12,3": ("iPhone 11 Pro", 26.0),
    "iPhone12,5": ("iPhone 11 Pro Max", 26.0),
    "iPhone13,1": ("iPhone 12 mini", 26.0),
    "iPhone13,2": ("iPhone 12", 26.0),
    "iPhone13,3": ("iPhone 12 Pro", 26.0),
    "iPhone13,4": ("iPhone 12 Pro Max", 26.0),
    "iPhone14,4": ("iPhone 13 mini", 26.0),
    "iPhone14,5": ("iPhone 13", 26.0),
    "iPhone14,2": ("iPhone 13 Pro", 26.0),
    "iPhone14,3": ("iPhone 13 Pro Max", 26.0),
    "iPhone14,7": ("iPhone 14", 26.0),
    "iPhone14,8": ("iPhone 14 Plus", 26.0),
    "iPhone15,2": ("iPhone 14 Pro", 24.0),
    "iPhone15,3": ("iPhone 14 Pro Max", 24.0),
    "iPhone15,4": ("iPhone 15", 26.0),
    "iPhone15,5": ("iPhone 15 Plus", 26.0),
    "iPhone16,1": ("iPhone 15 Pro", 24.0),
    "iPhone16,2": ("iPhone 15 Pro Max", 24.0),
}
DEFAULT_PHONE_MM = 26.0


def tan_half(angle_deg: float) -> float:
    return math.tan(math.radians(angle_deg) / 2.0)


def angle(size_mm: float, focal_mm: float) -> float:
    """Angle of view across one side of the sensor, degrees."""
    return math.degrees(2.0 * math.atan(size_mm / (2.0 * focal_mm)))


@dataclass
class Lens:
    """The shooting camera with its lens."""
    sensor_w: float
    sensor_h: float
    focal: float
    adapter: float = 1.0              # 0.71 for a Speed Booster: the picture is that much wider

    @property
    def valid(self) -> bool:
        return min(self.sensor_w, self.sensor_h, self.focal, self.adapter) > 0

    @property
    def effective_focal(self) -> float:
        return self.focal * self.adapter

    @property
    def diagonal(self) -> float:
        return math.hypot(self.sensor_w, self.sensor_h)

    @property
    def crop(self) -> float:
        """Crop factor of the sensor against full frame, by the diagonal."""
        return FULL_FRAME_DIAGONAL / self.diagonal

    @property
    def crop_by_width(self) -> float:
        return 36.0 / self.sensor_w

    @property
    def equivalent(self) -> float:
        """The full-frame focal length that gives the same picture."""
        return self.effective_focal * self.crop

    @property
    def h_fov(self) -> float:
        return angle(self.sensor_w, self.effective_focal)

    @property
    def v_fov(self) -> float:
        return angle(self.sensor_h, self.effective_focal)

    @property
    def d_fov(self) -> float:
        return angle(self.diagonal, self.effective_focal)


def phone_for(model: str | None) -> tuple[str, float, bool]:
    """(name, full-frame focal length in mm, known): what we know of the phone with this model id."""
    if model in PHONES:
        name, mm = PHONES[model]
        return name, mm, True
    if model and model.startswith("iPhone"):
        return f"iPhone ({model})", DEFAULT_PHONE_MM, False
    return model or "", 0.0, False


def phone_h_fov(equivalent_mm: float, aspect: float = 4 / 3) -> float:
    """Horizontal angle of a phone whose main camera is `equivalent_mm` in full-frame terms.

    That figure is for the whole 4:3 picture, by its diagonal. A 16:9 video from the same
    sensor keeps the width and drops the top and bottom, so the horizontal angle stays.
    """
    if equivalent_mm <= 0:
        return 0.0
    diagonal_tan = (FULL_FRAME_DIAGONAL / 2.0) / equivalent_mm
    width_share = aspect / math.hypot(aspect, 1.0)
    return math.degrees(2.0 * math.atan(diagonal_tan * width_share))


@dataclass
class Zone:
    """Where the shooting camera's picture lies inside the phone's: fractions of its width and height."""
    width: float
    height: float
    shift_x: float = 0.0              # fraction of the picture width, + is right
    shift_y: float = 0.0              # fraction of the picture height, + is down

    @property
    def wider(self) -> bool:
        """True when the camera sees more than the phone does: the zone does not fit in the picture."""
        return self.width > 1.0 or self.height > 1.0


def zone(lens: Lens, phone_h: float, aspect: float, shift_x: float = 0.0, shift_y: float = 0.0,
         scale: float = 1.0) -> Zone | None:
    """The shooting camera's part of the phone picture; None when the angles are not known.

    aspect is the phone picture's width / height; scale is the user's correction, 1 = as calculated. The same direction at the same height above
    the axis is `tan(angle)` of the picture plane, so the sizes are a ratio of tangents.
    """
    if not lens.valid or phone_h <= 0 or aspect <= 0 or scale <= 0:
        return None
    t_h = tan_half(phone_h)
    t_v = t_h / aspect
    return Zone(scale * tan_half(lens.h_fov) / t_h, scale * tan_half(lens.v_fov) / t_v, shift_x, shift_y)


def frame_box(z: Zone | None, use: bool = True) -> tuple[float, float, float, float]:
    """The area that "position in frame" refers to, as fractions of the phone's picture: x, y, width, height.

    The whole picture, or the part the shooting camera records when there is one that fits in it."""
    if not use or z is None or z.wider:
        return 0.0, 0.0, 1.0, 1.0
    return 0.5 + z.shift_x - z.width / 2, 0.5 + z.shift_y - z.height / 2, z.width, z.height

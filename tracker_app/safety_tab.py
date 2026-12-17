"""The Safety tab: what the shooting camera sees of the phone's picture."""
from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QVBoxLayout, QWidget

import theme
from engine import optics

CUSTOM = optics.CUSTOM
CAMERA_BUTTONS = [*optics.CAMERAS, CUSTOM]
LENS_BUTTONS = [*optics.LENSES, CUSTOM]


def number(low, high, decimals, value, suffix=""):
    box = QDoubleSpinBox()
    box.setLocale(QLocale(QLocale.English))
    box.setDecimals(decimals)
    box.setRange(low, high)
    box.setSingleStep(10 ** -decimals)
    box.setButtonSymbols(QDoubleSpinBox.NoButtons)
    box.setSuffix(suffix)
    box.setValue(value)
    return box


class SafetyTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.w, self.s = window, window.s
        self._fit_saved_choices()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 4, 0)
        box.setSpacing(12)

        cam = theme.Card("Shooting camera", "The camera that records the picture, and its lens. The angle of view "
                                            "and the crop factor follow from them.")
        cam.add(theme.label("Camera", "muted"))
        self.camera_buttons = cam.add(theme.Segmented(CAMERA_BUTTONS))
        self.camera_buttons.select(CAMERA_BUTTONS.index(self.s.cam_preset))
        self.camera_buttons.chosen.connect(self._camera_chosen)
        sizes = QHBoxLayout()
        self.sensor_w = self._field("Sensor width, mm", number(1, 100, 2, self.s.cam_sensor_w), sizes)
        self.sensor_h = self._field("Sensor height, mm", number(1, 100, 2, self.s.cam_sensor_h), sizes)
        self.sensor_row = QWidget()
        self.sensor_row.setLayout(sizes)
        sizes.setContentsMargins(0, 0, 0, 0)
        cam.add(self.sensor_row)
        cam.add(theme.label("Lens", "muted"))
        self.lens_buttons = cam.add(theme.Segmented(LENS_BUTTONS))
        self.lens_buttons.select(LENS_BUTTONS.index(self.s.lens_preset))
        self.lens_buttons.chosen.connect(self._lens_chosen)
        lens = QHBoxLayout()
        self.focal = self._field("Focal length, mm", number(1, 2000, 1, self.s.lens_focal), lens)
        self.adapter = self._field("Adapter factor (Speed Booster: 0.71)", number(0.3, 3, 2, self.s.lens_adapter), lens)
        self.lens_row = QWidget()
        self.lens_row.setLayout(lens)
        lens.setContentsMargins(0, 0, 0, 0)
        cam.add(self.lens_row)
        self.result = cam.add(theme.label("", "title", wrap=True))
        self.detail = cam.add(theme.label("", "muted", wrap=True))
        box.addWidget(cam)

        phone = theme.Card("Phone", "The camera that tracks the person. macOS does not tell the view of a phone "
                                    "used as a camera, so it is taken from the phone's model.")
        self.phone_text = phone.add(theme.label("", wrap=True))
        self.phone_fov = self._field("Horizontal angle of the phone, ° (0 = from the model)",
                                     number(0, 170, 1, self.s.phone_fov), None)
        phone.add(self.phone_fov.column)
        phone.add(theme.label("If the phone's picture is zoomed or cropped (Center Stage, zoom), enter its angle "
                              "by hand, or use Adjust below.", "muted", wrap=True))
        box.addWidget(phone)

        zone = theme.Card("Safety zone", "A rectangle on the preview: the part of the phone's picture that the "
                                         "camera records. Keep the subject inside it.")
        show = zone.add(window.check("Show the zone on the preview", "zone_on"))
        show.toggled.connect(lambda _: window.update_zone())
        inside = zone.add(window.check("Hold the person inside the zone (position in frame, thirds)", "frame_in_zone"))
        inside.toggled.connect(lambda _: window.update_zone())
        thirds = zone.add(window.check("Show the grid of thirds", "show_thirds"))
        thirds.toggled.connect(lambda _: window.preview.update())
        self.adjust_button = theme.button("Adjust on the picture", on_click=self.toggle_adjust)
        zone.row(self.adjust_button, theme.button("Reset adjustment", on_click=self.reset_adjust))
        self.adjust_text = zone.add(theme.label(
            "The angle is calculated, but the real picture may differ a little. Press Adjust, then drag the "
            "rectangle, drag a corner or scroll over the picture until it matches what the camera shows.",
            "muted", wrap=True))
        zone.add(window.slider("Size correction", "zone_scale", 0.5, 2.0, 0.01))
        zone.add(window.slider("Shift right, %", "zone_shift_x", -50, 50, 0.5))
        zone.add(window.slider("Shift up, %", "zone_shift_y", -50, 50, 0.5))
        self.zone_text = zone.add(theme.label("", wrap=True))
        box.addWidget(zone)
        box.addStretch(1)

        for spin in (self.sensor_w, self.sensor_h, self.focal, self.adapter, self.phone_fov):
            spin.valueChanged.connect(self._typed)
        for key in ("zone_scale", "zone_shift_x", "zone_shift_y"):
            window.sliders[key][0].valueChanged.connect(lambda _: window.update_zone())
        self._show_custom()
        self.refresh()

    def _fit_saved_choices(self):
        """Presets decide their numbers; an old or unknown choice becomes the matching preset or Custom."""
        s = self.s
        if s.cam_preset not in CAMERA_BUTTONS:
            match = [n for n, size in optics.CAMERAS.items() if size == (round(s.cam_sensor_w, 2), round(s.cam_sensor_h, 2))]
            s.cam_preset = match[0] if match else CUSTOM
        if s.cam_preset in optics.CAMERAS:
            s.cam_sensor_w, s.cam_sensor_h = optics.CAMERAS[s.cam_preset]
        if s.lens_preset not in LENS_BUTTONS:
            match = [n for n, mm in optics.LENSES.items() if mm == s.lens_focal and s.lens_adapter == 1.0]
            s.lens_preset = match[0] if match else CUSTOM
        if s.lens_preset in optics.LENSES:
            s.lens_focal, s.lens_adapter = optics.LENSES[s.lens_preset], 1.0

    @staticmethod
    def _field(title, spin, row):
        column = QWidget()
        v = QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(theme.label(title, "muted", wrap=True))
        v.addWidget(spin)
        if row is not None:
            row.addWidget(column)
        spin.column = column          # keeps the wrapper alive when it is added to a card later
        return spin

    def _show_custom(self):
        self.sensor_row.setVisible(self.s.cam_preset == CUSTOM)
        self.lens_row.setVisible(self.s.lens_preset == CUSTOM)

    # ---- choices ---------------------------------------------------------------

    def _camera_chosen(self, index):
        name = CAMERA_BUTTONS[index]
        self.s.cam_preset = name
        if name in optics.CAMERAS:
            self._set(self.sensor_w, optics.CAMERAS[name][0])
            self._set(self.sensor_h, optics.CAMERAS[name][1])
            self.s.cam_sensor_w, self.s.cam_sensor_h = optics.CAMERAS[name]
        self._show_custom()
        self.w.update_zone()

    def _lens_chosen(self, index):
        name = LENS_BUTTONS[index]
        self.s.lens_preset = name
        if name in optics.LENSES:
            self._set(self.focal, optics.LENSES[name])
            self._set(self.adapter, 1.0)
            self.s.lens_focal, self.s.lens_adapter = optics.LENSES[name], 1.0
        self._show_custom()
        self.w.update_zone()

    @staticmethod
    def _set(spin, value):
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def _typed(self, *_):
        s = self.s
        s.cam_sensor_w, s.cam_sensor_h = self.sensor_w.value(), self.sensor_h.value()
        s.lens_focal, s.lens_adapter, s.phone_fov = self.focal.value(), self.adapter.value(), self.phone_fov.value()
        self.w.update_zone()

    # ---- adjusting on the picture ------------------------------------------------

    def toggle_adjust(self):
        self.set_adjusting(not self.w.preview.adjust)

    def set_adjusting(self, on):
        preview = self.w.preview
        if on and not preview.zone_shown():
            self.w.say("The zone is adjusted on the camera's picture: connect the camera and turn the zone on.")
            on = False
        preview.adjust = on
        self.adjust_button.setText("Done adjusting" if on else "Adjust on the picture")
        self.adjust_button.setProperty("variant", "active" if on else None)
        self.adjust_button.style().unpolish(self.adjust_button)
        self.adjust_button.style().polish(self.adjust_button)
        preview.update()

    def reset_adjust(self):
        self.w.set_zone_adjustment(0.0, 0.0, 1.0)

    # ---- numbers -----------------------------------------------------------------

    def lens(self) -> optics.Lens:
        s = self.s
        return optics.Lens(s.cam_sensor_w, s.cam_sensor_h, s.lens_focal, s.lens_adapter)

    def caption(self) -> str:
        """What is written on the rectangle: the camera, the lens and the angle."""
        lens = self.lens()
        name = optics.CAMERA_CAPTION.get(self.s.cam_preset, "Camera")
        return f"{name} · {self.s.lens_focal:g} mm · {lens.h_fov:.1f}°"

    def phone_view(self, model: str | None):
        """(text, horizontal angle in degrees or 0 when unknown)."""
        if self.s.phone_fov > 0:
            return f"Angle entered by hand: {self.s.phone_fov:.1f}°.", self.s.phone_fov
        name, mm, known = optics.phone_for(model)
        if mm:
            h = optics.phone_h_fov(mm)
            note = "" if known else " The model is not in the list: a typical value is used, check the zone."
            return f"{name}: main camera, like {mm:.0f} mm on full frame, {h:.1f}° across.{note}", h
        return ("The view of this camera is not known. Enter its horizontal angle below.", 0.0)

    def refresh(self, model: str | None = None, aspect: float = 16 / 9):
        lens = self.lens()
        if lens.valid:
            self.result.setText(f"{lens.h_fov:.1f}° × {lens.v_fov:.1f}°  ·  crop {lens.crop:.2f}×")
            self.detail.setText(f"Like {lens.equivalent:.0f} mm on full frame. Diagonal angle {lens.d_fov:.1f}°. "
                                f"Crop factor by the sensor's diagonal; by its width it is {lens.crop_by_width:.2f}×.")
        else:
            self.result.setText("Enter the sensor and the focal length.")
            self.detail.setText("")
        text, phone_h = self.phone_view(model)
        self.phone_text.setText(text)
        z = optics.zone(lens, phone_h, aspect, scale=self.s.zone_scale) if lens.valid else None
        if z is None:
            self.zone_text.setText("The zone cannot be drawn until the phone's angle and the lens are known.")
        elif z.wider:
            self.zone_text.setText("This camera sees <b>more</b> than the phone does: the zone is larger than "
                                   "the preview, so the phone cannot show the whole shot.")
        else:
            self.zone_text.setText(f"The zone is {z.width:.0%} of the picture's width and {z.height:.0%} of its height.")
        return lens, phone_h

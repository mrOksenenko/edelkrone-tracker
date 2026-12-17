"""The Safety tab: what the shooting camera sees of the phone's picture."""
from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QHBoxLayout, QVBoxLayout, QWidget

import theme
from engine import optics

OTHER = "Other"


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
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 4, 0)
        box.setSpacing(12)

        cam = theme.Card("Shooting camera", "The camera that records the picture. Pick it and its lens: the "
                                            "sensor size, crop factor and angle follow.")
        self.camera_box = cam.add(QComboBox())
        self.camera_box.addItems(list(optics.CAMERAS))
        self.camera_box.setCurrentText(self.s.cam_preset if self.s.cam_preset in optics.CAMERAS else OTHER)
        self.camera_box.activated.connect(self._camera_chosen)
        sizes = QHBoxLayout()
        self.sensor_w = self._field("Sensor width, mm", number(1, 100, 2, self.s.cam_sensor_w), sizes)
        self.sensor_h = self._field("Sensor height, mm", number(1, 100, 2, self.s.cam_sensor_h), sizes)
        cam.body.addLayout(sizes)
        self.lens_box = cam.add(QComboBox())
        self.lens_box.addItems(list(optics.LENSES))
        self.lens_box.setCurrentText(self.s.lens_preset if self.s.lens_preset in optics.LENSES else OTHER)
        self.lens_box.activated.connect(self._lens_chosen)
        lens = QHBoxLayout()
        self.focal = self._field("Focal length, mm", number(1, 2000, 1, self.s.lens_focal), lens)
        self.adapter = self._field("Adapter factor", number(0.3, 3, 2, self.s.lens_adapter), lens)
        cam.body.addLayout(lens)
        cam.add(theme.label("Adapter factor: 1 for a plain lens, 0.71 for a Speed Booster.", "muted", wrap=True))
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
                              "by hand. To check the zone, hold a ruler at some distance and compare what the "
                              "camera shows with the rectangle.", "muted", wrap=True))
        box.addWidget(phone)

        zone = theme.Card("Safety zone", "A rectangle on the preview: the part of the phone's picture that the "
                                         "camera records. Keep the subject inside it.")
        show = zone.add(window.check("Show the zone on the preview", "zone_on"))
        show.toggled.connect(lambda _: window.update_zone())
        zone.add(window.slider("Shift the zone right, %", "zone_shift_x", -30, 30, 1))
        zone.add(window.slider("Shift the zone up, %", "zone_shift_y", -30, 30, 1))
        zone.add(theme.label("The camera sits beside the phone, so the two see a little different part of the "
                             "scene. Shift the zone until it matches what the camera shows at the usual distance.",
                             "muted", wrap=True))
        self.zone_text = zone.add(theme.label("", wrap=True))
        box.addWidget(zone)
        box.addStretch(1)

        for spin in (self.sensor_w, self.sensor_h, self.focal, self.adapter, self.phone_fov):
            spin.valueChanged.connect(self._typed)
        for key in ("zone_shift_x", "zone_shift_y"):
            window.sliders[key][0].valueChanged.connect(lambda _: window.update_zone())
        self.refresh()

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

    # ---- choices ---------------------------------------------------------------

    def _camera_chosen(self, _):
        name = self.camera_box.currentText()
        self.s.cam_preset = name
        size = optics.CAMERAS.get(name)
        if size:
            self._set(self.sensor_w, size[0])
            self._set(self.sensor_h, size[1])
        self._typed()

    def _lens_chosen(self, _):
        name = self.lens_box.currentText()
        self.s.lens_preset = name
        mm = optics.LENSES.get(name)
        if mm:
            self._set(self.focal, mm)
        self._typed()

    @staticmethod
    def _set(spin, value):
        spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(False)

    def _typed(self, *_):
        s = self.s
        s.cam_sensor_w, s.cam_sensor_h = self.sensor_w.value(), self.sensor_h.value()
        s.lens_focal, s.lens_adapter, s.phone_fov = self.focal.value(), self.adapter.value(), self.phone_fov.value()
        # typing a size that no preset has makes it "Other"
        match = [n for n, size in optics.CAMERAS.items() if size == (round(s.cam_sensor_w, 2), round(s.cam_sensor_h, 2))]
        self.camera_box.setCurrentText(match[0] if match else OTHER)
        s.cam_preset = self.camera_box.currentText()
        lenses = [n for n, mm in optics.LENSES.items() if mm == s.lens_focal]
        self.lens_box.setCurrentText(lenses[0] if lenses else OTHER)
        s.lens_preset = self.lens_box.currentText()
        self.w.update_zone()

    # ---- numbers -----------------------------------------------------------------

    def lens(self) -> optics.Lens:
        s = self.s
        return optics.Lens(s.cam_sensor_w, s.cam_sensor_h, s.lens_focal, s.lens_adapter)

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
        z = optics.zone(lens, phone_h, aspect) if lens.valid else None
        if z is None:
            self.zone_text.setText("The zone cannot be drawn until the phone's angle and the lens are known.")
        elif z.wider:
            self.zone_text.setText("This camera sees <b>more</b> than the phone does: the zone is larger than "
                                   "the preview, so the phone cannot show the whole shot.")
        else:
            self.zone_text.setText(f"The zone is {z.width:.0%} of the picture's width and {z.height:.0%} of its height.")
        return lens, phone_h

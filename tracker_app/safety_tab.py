"""The Safety tab: what the shooting camera sees of the phone's picture."""
from __future__ import annotations

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox,
    QVBoxLayout, QWidget,
)

import theme
from engine import lenslib, optics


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


class _Ask(QDialog):
    """A small form with OK and Cancel."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(340)
        self.form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name")
        self.form.addRow("Name", self.name)
        box = QVBoxLayout(self)
        box.addLayout(self.form)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        box.addWidget(self.buttons)

    def _accept(self):
        if self.name.text().strip():
            self.accept()
        else:
            self.name.setFocus()


class AddCameraDialog(_Ask):
    def __init__(self, parent, camera=None):
        super().__init__(parent, "Edit the camera" if camera else "Add a camera")
        self.sensor = QComboBox()
        self.sensor.addItems([*lenslib.SENSORS, lenslib.CUSTOM_SENSOR])
        self.sensor.setCurrentText("Super 35")
        self.form.addRow("Sensor", self.sensor)
        self.size_w, self.size_h = number(1, 100, 2, 23.5), number(1, 100, 2, 13.2)
        self.form.addRow("Width of the picture, mm", self.size_w)
        self.form.addRow("Height of the picture, mm", self.size_h)
        self.sensor.currentTextChanged.connect(self._shown)
        if camera:
            self.name.setText(camera["name"])
            self.sensor.setCurrentText(camera["sensor"])
            self.size_w.setValue(camera["w"])
            self.size_h.setValue(camera["h"])
        self._shown(self.sensor.currentText(), keep=bool(camera))

    def _shown(self, text, keep=False):
        custom = text == lenslib.CUSTOM_SENSOR
        for box in (self.size_w, self.size_h):
            self.form.labelForField(box).setVisible(custom)
            box.setVisible(custom)
        if not custom and not keep:
            self.size_w.setValue(lenslib.SENSORS[text][0])
            self.size_h.setValue(lenslib.SENSORS[text][1])

    def values(self):
        return self.name.text().strip(), self.sensor.currentText(), self.size_w.value(), self.size_h.value()


class AddLensDialog(_Ask):
    def __init__(self, parent, lens=None):
        super().__init__(parent, "Edit the lens" if lens else "Add a lens")
        self.focal = number(1, 2000, 1, lens["focal"] if lens else 35.0, " mm")
        self.form.addRow("Focal length (as written on the lens)", self.focal)
        self.adapter = number(0.3, 3, 2, lens.get("adapter", 1.0) if lens else 1.0)
        self.form.addRow("Adapter factor (none: 1; Speed Booster: 0.71)", self.adapter)
        if lens:
            self.name.setText(lens["name"])

    def values(self):
        return self.name.text().strip(), self.focal.value(), self.adapter.value()


def column(title, combo, buttons):
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    v.addWidget(theme.label(title, "muted"))
    v.addWidget(combo)
    row = QHBoxLayout()
    for b in buttons:
        row.addWidget(b)
    v.addLayout(row)
    return box


class SafetyTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.w, self.s = window, window.s
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 4, 0)
        box.setSpacing(12)

        cam = theme.Card("Camera", "The camera that records the picture and its lens. The angle of view and the "
                                   "crop factor follow from them. Add your own with the buttons; a lens also keeps "
                                   "its focus calibration (Focus tab).")
        self.camera_combo, self.lens_combo = QComboBox(), QComboBox()
        self.camera_combo.activated.connect(self._camera_chosen)
        self.lens_combo.activated.connect(self._lens_chosen)
        pair = QHBoxLayout()
        pair.setSpacing(16)
        pair.addWidget(column("Camera", self.camera_combo, (
            theme.button("Add", on_click=self.add_camera), theme.button("Edit", on_click=self.edit_camera),
            theme.button("Delete", on_click=self.delete_camera))), 1)
        pair.addWidget(column("Lens", self.lens_combo, (
            theme.button("Add", on_click=self.add_lens), theme.button("Edit", on_click=self.edit_lens),
            theme.button("Delete", on_click=self.delete_lens))), 1)
        holder = QWidget()
        holder.setLayout(pair)
        pair.setContentsMargins(0, 0, 0, 0)
        cam.add(holder)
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

        self.phone_fov.valueChanged.connect(self._typed)
        for key in ("zone_scale", "zone_shift_x", "zone_shift_y"):
            window.sliders[key][0].valueChanged.connect(lambda _: window.update_zone())
        self.fill()
        self.refresh()

    @staticmethod
    def _field(title, spin, row):
        column_ = QWidget()
        v = QVBoxLayout(column_)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(theme.label(title, "muted", wrap=True))
        v.addWidget(spin)
        if row is not None:
            row.addWidget(column_)
        spin.column = column_          # keeps the wrapper alive when it is added to a card later
        return spin

    # ---- the lists ---------------------------------------------------------------

    def fill(self):
        """Shows the lists and the chosen camera and lens."""
        s = self.s
        for combo, items, name in ((self.camera_combo, s.cameras, s.camera_name), (self.lens_combo, s.lenses, s.lens_name)):
            combo.blockSignals(True)
            combo.clear()
            for item in items:
                combo.addItem(item["name"])
            combo.setCurrentText(name)
            combo.blockSignals(False)

    def _camera_chosen(self, index):
        lenslib.choose_camera(self.s, self.s.cameras[index]["name"])
        self.w.update_zone()
        self.refresh()

    def _lens_chosen(self, index):
        lenslib.choose_lens(self.s, self.s.lenses[index]["name"])
        self.w.lens_changed()

    def add_camera(self):
        dialog = AddCameraDialog(self.w)
        if dialog.exec():
            name, sensor, width, height = dialog.values()
            lenslib.add_camera(self.s, name, sensor, width, height)
            self.s.save()
            self.fill()
            self.w.update_zone()
            self.refresh()

    def edit_camera(self):
        old = self.s.camera_name
        dialog = AddCameraDialog(self.w, lenslib.current_camera(self.s))
        if dialog.exec():
            lenslib.edit_camera(self.s, old, *dialog.values())
            self.s.save()
            self.fill()
            self.w.update_zone()
            self.refresh()

    def delete_camera(self):
        name = self.s.camera_name
        if len(self.s.cameras) <= 1:
            QMessageBox.information(self.w, "Delete the camera", "The last camera cannot be deleted.")
            return
        if QMessageBox.question(self.w, "Delete the camera", f"Delete the camera \"{name}\"?") == QMessageBox.Yes:
            lenslib.delete_camera(self.s, name)
            self.s.save()
            self.fill()
            self.w.update_zone()
            self.refresh()

    def add_lens(self):
        dialog = AddLensDialog(self.w)
        if dialog.exec():
            lenslib.add_lens(self.s, *dialog.values())
            self.s.save()
            self.w.lens_changed()

    def edit_lens(self):
        old = self.s.lens_name
        dialog = AddLensDialog(self.w, lenslib.current_lens(self.s))
        if dialog.exec():
            lenslib.edit_lens(self.s, old, *dialog.values())
            self.s.save()
            self.w.lens_changed()

    def delete_lens(self):
        name = self.s.lens_name
        if len(self.s.lenses) <= 1:
            QMessageBox.information(self.w, "Delete the lens", "The last lens cannot be deleted.")
            return
        have = lenslib.summary(lenslib.current_lens(self.s))
        if QMessageBox.question(self.w, "Delete the lens", f"Delete the lens \"{name}\" with its focus calibration "
                                                          f"({have})?") == QMessageBox.Yes:
            lenslib.delete_lens(self.s, name)
            self.s.save()
            self.w.lens_changed()

    def _typed(self, *_):
        self.s.phone_fov = self.phone_fov.value()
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
        return f"{self.s.camera_name or 'Camera'} · {self.s.lens_focal:g} mm · {lens.h_fov:.1f}°"

    def phone_view(self, model: str | None, connected: bool = True):
        """(text, horizontal angle in degrees or 0 when unknown). The model is that of the camera connected now."""
        if self.s.phone_fov > 0:
            note = " That is very narrow: is it a slip? Enter 0 to use the phone's model." if self.s.phone_fov < 20 else ""
            return f"Angle entered by hand: {self.s.phone_fov:.1f}°.{note}", self.s.phone_fov
        if not connected:
            return ("No camera is connected, so no phone model is known. Connect the iPhone (Tracking tab) "
                    "or enter the angle by hand below.", 0.0)
        name, mm, known = optics.phone_for(model)
        if mm:
            h = optics.phone_h_fov(mm)
            note = "" if known else " The model is not in the list: a typical value is used, check the zone."
            return f"{name}: main camera, like {mm:.0f} mm on full frame, {h:.1f}° across.{note}", h
        return ("The connected camera is not an iPhone, so its view is not known. Enter its horizontal angle "
                "below.", 0.0)

    def refresh(self, model: str | None = None, aspect: float = 16 / 9, connected: bool = True):
        lens = self.lens()
        if lens.valid:
            self.result.setText(f"{lens.h_fov:.1f}° × {lens.v_fov:.1f}°  ·  crop {lens.crop:.2f}×")
            self.detail.setText(f"Sensor {self.s.cam_sensor_w:g} × {self.s.cam_sensor_h:g} mm"
                                f"{'' if self.s.lens_adapter == 1 else f', adapter {self.s.lens_adapter:g}×'}. "
                                f"Like {lens.equivalent:.0f} mm on full frame. Diagonal angle {lens.d_fov:.1f}°. "
                                f"Crop factor by the sensor's diagonal; by its width it is {lens.crop_by_width:.2f}×.")
        else:
            self.result.setText("Enter the sensor and the focal length.")
            self.detail.setText("")
        text, phone_h = self.phone_view(model, connected)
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

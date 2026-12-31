"""edelkrone Tracker: the window."""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QLocale, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

import theme
from draw_tab import DrawTab
from engine import focus, grouping, lenslib, optics, telemetry, vision
from engine.rig import Rig
from engine.settings import Settings
from engine.tracking import Tracker
from keys_card import KeysCard
from safety_tab import SafetyTab

LOG = Path.home() / "Library/Logs/edelkrone Tracker.log"
STATE_TEXT = {"tracking": "Tracking", "following": "Following", "searching": "Searching",
              "lost": "Target lost", "idle": "Idle"}
STATE_COLOUR = {"tracking": theme.GREEN, "following": theme.AMBER, "searching": theme.AMBER,
                "lost": theme.RED, "idle": theme.MUTED_FG}
FRAMING = (("Left third", 1 / 3), ("Center", 0.5), ("Right third", 2 / 3))


LOST_CAMERA = "The camera disconnected.\nPress Connect camera to connect again."
NO_CAMERA = "No camera connected.\nChoose one on the Devices tab and press Connect camera."
FROZEN_AFTER = 8.0      # seconds without a new picture
WAIT_HINT_AFTER = 3.0
NOT_LIVE = "Waiting for a live picture: the camera is open but the image does not change."
SONY_HINT = ("Sony shows only its placeholder. On the camera set Menu → Setup → USB Connection → PC Remote,\n"
             "plug the cable straight into the Mac (no hub), then switch the camera off and on.")


class Bridge(QObject):
    """Carries messages from worker threads into the window."""
    rig = Signal(str, object)
    frame = Signal(object, object, object, float)   # image, boxes, view, fps
    camera_error = Signal(str)
    camera_access = Signal(bool)


class CameraThread(threading.Thread):
    def __init__(self, index, settings, tracker, rig, bridge, recorder=None):
        super().__init__(daemon=True)
        self.index, self.s, self.tracker, self.rig, self.bridge = index, settings, tracker, rig, bridge
        self.recorder = recorder
        self.follower = focus.Follower(settings)
        self.lens = None                # never read: the phone focuses by itself, the app does not touch it
        self.focus_note, self._note_logged = "", ("", 0.0)   # what the follower is doing, in words
        self.running = True
        self.live = False           # a still placeholder is not a picture from the camera
        self.started = time.time()
        self.chosen = None          # a box (x, y, w, h in picture pixels) drawn round an object to follow
        self.pending = False        # a frame is waiting for the window: do not queue more

    def run(self):
        try:
            self._loop()
        except Exception as e:
            logging.exception("camera thread")
            self.fail(f"Camera error: {type(e).__name__}: {e}")

    def _focus(self, now, view):
        """The ring position the follower wants. The phone's own focus is left entirely to the phone."""
        s = self.s
        if not s.focus_follow:
            self.follower.reset()
            self.focus_note = ""
            return
        x, note = None, ""
        if not self.rig.focus_ready:
            note = "Learn the lens first."
        elif not self.rig.armed:
            note = "Waiting: the ring follows while tracking is on (Start tracking)."
        elif view.state != "tracking":
            note = "Nobody is tracked: the ring stays where it is."
        elif s.focus_source == "lens":
            x = self.lens
            note = "" if x else "The phone does not report its focus: use the size of the person."
        elif self.tracker.size_ok:
            x = self.tracker.size_frac
        else:
            note = "The whole person is not in the picture (cut off by the frame): the ring stays where it is."
        target = self.follower.update(now, x, s.focus_source)
        self.rig.head_ahead(max(abs(self.tracker.target_c[0]), abs(self.tracker.target_c[1])))   # the forecast of the head
        if x is not None and not note:
            want = focus.percent_for(s, s.focus_source, x)
            note = focus.problem(s, s.focus_source) or f"Following: person size {x:.2f}, ring should be at {want:.0f} %."
        if target is not None:
            self.rig.focus_target(target)
        self.focus_note = note
        kind = note.split(":")[0]                          # the reason, not the numbers
        if kind != self._note_logged[0] or now - self._note_logged[1] > 10.0:
            self._note_logged = (kind, now)
            logging.info("focus follow: %s (target %s)", note, None if target is None else round(target, 1))

    def fail(self, text):
        if self.running:            # a camera we already let go of has nothing to report
            self.bridge.camera_error.emit(text)

    def _loop(self):
        cap = cv2.VideoCapture(self.index, cv2.CAP_AVFOUNDATION)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not cap.isOpened():
            self.fail("The camera did not open.\nPress Connect camera to try again.")
            return
        detectors = {}
        previous, changed, fps_t, frames, fps = None, time.time(), time.time(), 0, 0.0
        failures = 0
        while self.running:
            ok, image = cap.read()
            if not ok:
                failures += 1
                if failures > 50:
                    logging.info("camera lost: no frames")
                    self.fail(LOST_CAMERA)
                    break
                time.sleep(0.05)
                continue
            failures = 0
            now = time.time()
            thumb = image[::16, ::16]
            if previous is None or previous.shape != thumb.shape or (thumb != previous).any():
                self.live = self.live or previous is not None
                changed = now
            previous = thumb.copy()
            if self.live and now - changed > FROZEN_AFTER:
                logging.info("camera lost: the picture froze")
                self.fail(LOST_CAMERA)
                break
            mode = self.s.mode
            key = (mode, self.s.object_tracker) if mode == "object" else mode
            if key not in detectors:
                try:
                    if mode == "object" and self.s.object_tracker == "vit":
                        try:
                            detectors[key] = vision.VitTracker()
                        except Exception as e:                  # no model file: the Apple tracker does it
                            logging.info("ViT tracker not available (%s): using Apple Vision", e)
                            self.bridge.rig.emit("say", f"ViT tracker is not available ({e}): using Apple Vision.")
                            self.s.object_tracker = "vision"
                            key = (mode, "vision")
                    if key not in detectors:
                        detectors[key] = (vision.PersonDetector() if mode == "person" else
                                          vision.ObjectTracker() if mode == "object" else vision.FaceDetector())
                except Exception as e:
                    self.fail(f"The detector failed to start: {e}")
                    break
            h, w = image.shape[:2]
            chosen, self.chosen = self.chosen, None
            if chosen is not None and mode == "object":
                detectors[key].start((w, h), chosen)
            boxes = detectors[key](image)
            command, view = self.tracker.update(boxes, w, h, now, self.rig.armed, fresh=now - changed < 0.5)
            self.rig.set_command(command)
            self._focus(now, view)
            frames += 1
            if now - fps_t >= 1.0:
                fps, frames, fps_t = frames / (now - fps_t), 0, now
            if self.recorder is not None and self.recorder.active:      # what the tracker wanted, before the switches
                self.recorder.row(view.state, len(boxes), view.err,
                                  (command.pan * (-1 if self.s.invert_pan else 1),
                                   command.tilt * (-1 if self.s.invert_tilt else 1), command.slide),
                                  self.rig.pose_now(), fps)
            if not self.pending:
                self.pending = True
                self.bridge.frame.emit(image, boxes, view, fps)
        cap.release()


class Preview(QWidget):
    """The picture with boxes, thirds and the spot the person is kept on."""
    aim = Signal(float, float)       # normalised
    pick = Signal(float, float)      # frame pixels
    select = Signal(float, float, float, float)      # a box drawn round an object: x, y, w, h in frame pixels
    zone_adjusted = Signal(float, float, float)      # shift right %, shift up %, size correction

    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self.image = self.view = None
        self.boxes = []
        self.armed = False
        self.message = NO_CAMERA
        self.zone = None                 # (shooting camera's Lens, phone's horizontal angle, caption)
        self.frame = (0.0, 0.0, 1.0, 1.0)    # area that "position in frame" refers to: x, y, w, h of the picture
        self.adjust = False              # the zone can be dragged and resized
        self._drag = None
        self.drawing = False             # object mode: a box can be drawn round the thing to follow
        self._band = None                # (start, now) of the box being drawn, widget pixels
        self.setMouseTracking(True)
        self.setMinimumSize(640, 360)
        self.setCursor(Qt.CrossCursor)

    def show_frame(self, image, boxes, view):
        h, w = image.shape[:2]
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        self.image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self.boxes, self.view, self.message = boxes, view, ""
        self.update()

    def _rect(self):
        iw, ih = (self.image.width(), self.image.height()) if self.image else (16, 9)
        k = min(self.width() / iw, self.height() / ih)
        return QRectF((self.width() - iw * k) / 2, (self.height() - ih * k) / 2, iw * k, ih * k)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QPainterPath()
        card.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        p.fillPath(card, QColor(theme.CARD))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawPath(card)
        p.setClipPath(card)
        r = self._rect()
        if self.image:
            p.drawImage(r, self.image)
        k = r.width() / (self.image.width() if self.image else 16)

        self._paint_zone(p, r)
        fx, fy, fw, fh = self.frame
        area = QRectF(r.x() + r.width() * fx, r.y() + r.height() * fy, r.width() * fw, r.height() * fh)
        if self.s.show_thirds:
            p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
            for f in (1 / 3, 2 / 3):
                p.drawLine(QPointF(area.x() + area.width() * f, area.top()), QPointF(area.x() + area.width() * f, area.bottom()))
                p.drawLine(QPointF(area.left(), area.y() + area.height() * f), QPointF(area.right(), area.y() + area.height() * f))

        chosen = self.view.box if self.view else None
        for b in self.boxes:
            mine = chosen is not None and tuple(b) == tuple(chosen)
            colour = QColor(theme.GREEN if self.armed else theme.FG) if mine else QColor(255, 255, 255, 90)
            p.setPen(QPen(colour, 2 if mine else 1))
            p.drawRoundedRect(QRectF(r.x() + b[0] * k, r.y() + b[1] * k, b[2] * k, b[3] * k), 6, 6)
        if self.view and self.view.point:
            p.setBrush(QColor(theme.AMBER))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(r.x() + self.view.point[0] * k, r.y() + self.view.point[1] * k), 5, 5)

        if self.image and not self.message:
            c = QPointF(area.x() + area.width() * self.s.target_x, area.y() + area.height() * self.s.target_y)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.BLUE), 2))
            p.drawEllipse(c, 16, 16)
            p.drawLine(c + QPointF(-26, 0), c + QPointF(-8, 0))
            p.drawLine(c + QPointF(8, 0), c + QPointF(26, 0))
            p.drawLine(c + QPointF(0, -26), c + QPointF(0, -8))
            p.drawLine(c + QPointF(0, 8), c + QPointF(0, 26))

        if self._band is not None:
            p.setBrush(QColor(52, 211, 153, 40))
            p.setPen(QPen(QColor(theme.GREEN), 2, Qt.DashLine))
            p.drawRect(QRectF(*self._band[0], 0, 0).united(QRectF(*self._band[1], 0, 0)))
        elif self.drawing and self.image and not self.message and not (self.view and self.view.box):
            p.setPen(QColor(theme.AMBER))
            p.drawText(QRectF(0, 12, self.width(), 24), Qt.AlignHCenter,
                       "Drag a box round the thing to follow")

        if self.message:
            p.setPen(QColor(theme.MUTED_FG))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.message)

    def zone_shown(self):
        return bool(self.image and not self.message and self.zone and self.s.zone_on)

    def _zone_box(self, r):
        """(Zone, its rectangle in widget pixels), or None when there is nothing to show."""
        if not self.zone_shown():
            return None
        lens, phone_h, _ = self.zone
        z = optics.zone(lens, phone_h, self.image.width() / self.image.height(),
                        self.s.zone_shift_x / 100, -self.s.zone_shift_y / 100, self.s.zone_scale)
        if z is None:
            return None
        w, h = r.width() * z.width, r.height() * z.height
        centre = QPointF(r.center().x() + z.shift_x * r.width(), r.center().y() + z.shift_y * r.height())
        return z, QRectF(centre.x() - w / 2, centre.y() - h / 2, w, h)

    def _paint_zone(self, p, r):
        """The part of the phone's picture that the shooting camera records."""
        got = self._zone_box(r)
        if got is None:
            return
        z, box = got
        caption = self.zone[2]
        shade = QPainterPath()
        shade.setFillRule(Qt.OddEvenFill)
        shade.addRect(r)
        shade.addRect(box.intersected(r))
        p.fillPath(shade, QColor(0, 0, 0, 110))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.AMBER), 3 if self.adjust else 2, Qt.DashLine if self.adjust else Qt.SolidLine))
        p.drawRect(box)
        if self.adjust:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.AMBER))
            for corner in self._corners(box):
                p.drawRect(QRectF(corner.x() - 6, corner.y() - 6, 12, 12))
            caption += "   ·   drag, pull a corner, scroll"
        text = caption + ("  ·  wider than the phone sees" if z.wider else "")
        shown = box.intersected(r)
        font = p.font()
        font.setPointSizeF(max(9.0, font.pointSizeF()))
        p.setFont(font)
        tw = p.fontMetrics().horizontalAdvance(text) + 14
        tag = QRectF(shown.left() + 6, shown.bottom() - 28, min(tw, shown.width() - 12), 22)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(tag, 5, 5)
        p.setPen(QColor(theme.AMBER))
        p.drawText(tag, Qt.AlignCenter, p.fontMetrics().elidedText(text, Qt.ElideRight, int(tag.width()) - 8))
        p.setBrush(Qt.NoBrush)                      # the boxes after this are outlines

    @staticmethod
    def _corners(box):
        return [box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft()]

    # ---- adjusting the zone with the mouse ---------------------------------------

    def _adjusted(self, r, centre, width, z, box):
        """Reports a new centre and width of the zone, as the settings keep it."""
        base = r.width() * z.width / self.s.zone_scale          # its width at scale 1
        scale = min(2.0, max(0.5, width / base))
        self.zone_adjusted.emit((centre.x() - r.center().x()) / r.width() * 100,
                                -(centre.y() - r.center().y()) / r.height() * 100, scale)

    def _adjust_press(self, pos):
        r = self._rect()
        got = self._zone_box(r)
        if got is None:
            return
        z, box = got
        corners = self._corners(box)
        for i, c in enumerate(corners):
            if math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= 16:
                self._drag = ("size", corners[(i + 2) % 4])
                return
        if box.contains(pos):
            self._drag = ("move", pos - box.center())

    def _adjust_drag(self, pos):
        r = self._rect()
        got = self._zone_box(r)
        if got is None or self._drag is None:
            return
        z, box = got
        kind, hold = self._drag
        if kind == "move":
            self._adjusted(r, pos - hold, box.width(), z, box)
            return
        width = max(abs(pos.x() - hold.x()), 24.0)
        height = width * box.height() / box.width()
        side = lambda a, b: 1 if a >= b else -1
        centre = QPointF(hold.x() + side(pos.x(), hold.x()) * width / 2, hold.y() + side(pos.y(), hold.y()) * height / 2)
        self._adjusted(r, centre, width, z, box)

    def wheelEvent(self, event):
        if not self.adjust:
            return
        r = self._rect()
        got = self._zone_box(r)
        if got is not None:
            z, box = got
            self._adjusted(r, box.center(), box.width() * math.exp(event.angleDelta().y() / 1200.0), z, box)

    def mouseMoveEvent(self, event):
        if self._band is not None:
            r = self._rect()
            p = event.position()
            self._band = (self._band[0], (min(max(p.x(), r.left()), r.right()), min(max(p.y(), r.top()), r.bottom())))
            self.update()
        elif self.adjust and self._drag:
            self._adjust_drag(event.position())
        elif self.adjust:
            got = self._zone_box(self._rect())
            near = got and any(math.hypot(event.position().x() - c.x(), event.position().y() - c.y()) <= 16
                               for c in self._corners(got[1]))
            self.setCursor(Qt.SizeFDiagCursor if near else Qt.SizeAllCursor if got and got[1].contains(event.position())
                           else Qt.CrossCursor)

    def mouseReleaseEvent(self, event):
        self._drag = None
        self._finish_box()

    def mousePressEvent(self, event):
        if self.adjust:
            if event.button() == Qt.LeftButton:
                self._adjust_press(event.position())
            return
        r = self._rect()
        if not r.contains(event.position()):
            return
        if self.drawing and event.button() == Qt.LeftButton and self.image:
            p = event.position()
            self._band = ((p.x(), p.y()), (p.x(), p.y()))
            return
        x = (event.position().x() - r.x()) / r.width()
        y = (event.position().y() - r.y()) / r.height()
        if event.button() == Qt.RightButton and self.image:
            self.pick.emit(x * self.image.width(), y * self.image.height())

    def _finish_box(self):
        if self._band is None:
            return
        (x0, y0), (x1, y1) = self._band
        self._band = None
        self.update()
        r = self._rect()
        k = self.image.width() / r.width()
        left, top = (min(x0, x1) - r.x()) * k, (min(y0, y1) - r.y()) * k
        w, h = abs(x1 - x0) * k, abs(y1 - y0) * k
        if w > 12 and h > 12:                         # a click is no box
            self.select.emit(left, top, w, h)

    def mouseDoubleClickEvent(self, event):
        if self.adjust:
            return
        r = self._rect()
        if event.button() == Qt.LeftButton and r.contains(event.position()):
            fx, fy, fw, fh = self.frame
            self.aim.emit(((event.position().x() - r.x()) / r.width() - fx) / fw,
                          ((event.position().y() - r.y()) / r.height() - fy) / fh)


BUILD = 7                   # the number of this build, shown in the header
AUTHOR = "Kirill Oksenenko"
CONTACT = "https://github.com/mrOksenenko/edelkrone-tracker/issues"   # questions and feedback
LASER_SHOWN = False         # so is the laser: no Draw tab and no laser button
FOLLOW_SHOWN = False        # the slider following the subject is put away for now


class Window(QMainWindow):
    def __init__(self, settings: Settings, live: bool = True):
        super().__init__()
        self.s = settings
        if not FOLLOW_SHOWN:
            settings.slide_follow = False
        self.live = live
        self.bridge = Bridge()
        self.rig = Rig(settings, emit=lambda kind, data=None: self.bridge.rig.emit(kind, data))
        self.tracker = Tracker(settings)
        self.recorder = telemetry.Recorder()
        self.focus_pct = None
        self.frame_aspect = 16 / 9
        self.camera = None
        self.camera_id = None                    # the one that is open now
        self.camera_info = None                  # its entry of vision.list_cameras (name, model)
        self.preferred_camera = settings.camera_id
        self.units = []
        self.info = None
        self.sliders = {}

        self.setWindowTitle("edelkrone Tracker")
        self.resize(1360, 860)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(16, 14, 16, 8)
        layout.setSpacing(16)

        # left: header, picture, framing, start / stop
        left = QVBoxLayout()
        left.setSpacing(12)
        layout.addLayout(left, 1)
        header = QHBoxLayout()
        header.addWidget(theme.label("edelkrone Tracker", "title"))
        header.addWidget(theme.label(f"Build {BUILD} · by {AUTHOR}", "muted"))
        header.addStretch(1)
        self.device_badge = theme.label("Not connected", "badge")
        self.state_badge = theme.label("Idle", "badge")
        self.fps_badge = theme.label("– fps", "badge")
        for badge in (self.device_badge, self.state_badge, self.fps_badge):
            header.addWidget(badge)
        left.addLayout(header)

        self.preview = Preview(settings)
        self.preview.aim.connect(self.set_target)
        self.preview.pick.connect(self.tracker.pick)
        self.preview.select.connect(self.select_object)
        self.preview.zone_adjusted.connect(self.set_zone_adjustment)
        left.addWidget(self.preview, 1)

        self.framing = theme.Segmented([f"{name}  ({i + 1})" for i, (name, _) in enumerate(FRAMING)])
        self.framing.chosen.connect(self.frame_subject)
        left.addWidget(self.framing)
        self.slide_mode = QWidget()                 # only while a slider is connected
        mode_row = QHBoxLayout(self.slide_mode)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(12)
        self.slide_mode_title = theme.label("Slider in tracking")
        mode_row.addWidget(self.slide_mode_title)
        self.slide_choice = theme.Segmented(["Follows the person", "Stays where it is"])
        self.slide_choice.select(0 if settings.slide_follow else 1)
        self.slide_choice.chosen.connect(lambda i: self.set_slide_follow(i == 0))
        mode_row.addWidget(self.slide_choice, 1)
        self.slide_mode.setVisible(False)
        left.addWidget(self.slide_mode)
        self.slide_warning = theme.label("", "muted", wrap=True)
        self.slide_warning.setStyleSheet(f"color: {theme.AMBER};")
        self.slide_warning.setVisible(False)
        left.addWidget(self.slide_warning)
        left.addWidget(self._manual_panel())

        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        self.arm_button = theme.button("Start tracking  (T)", "primary", self.toggle_arm)
        self.arm_button.setMinimumHeight(48)
        stop = theme.button("Stop  (Space)", "destructive", self.stop_all)
        stop.setMinimumHeight(48)
        buttons.addWidget(self.arm_button, 2)
        buttons.addWidget(stop, 1)
        left.addLayout(buttons)

        # right: tabs
        side = QWidget()
        side.setFixedWidth(470)
        right = QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(12)
        layout.addWidget(side)
        draw_name, draw_page = (["Draw"], [self._draw_tab]) if LASER_SHOWN else ([], [])
        self.tabs = theme.Segmented(["Devices", "Tracking", "Motion", "Slider", "Focus", *draw_name, "Safety"])
        right.addWidget(self.tabs)
        self.pages = QStackedWidget()
        right.addWidget(self.pages, 1)
        if not LASER_SHOWN:
            self._draw_tab()                     # built but in no tab: the messages of the rig still reach it
        for build in (self._devices_tab, self._tracking_tab, self._motion_tab, self._slider_tab, self._focus_tab,
                      *draw_page, self._safety_tab):
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            area.setFocusPolicy(Qt.NoFocus)
            area.setWidget(build())
            self.pages.addWidget(area)
        self.tabs.chosen.connect(self.show_tab)
        self.show_tab(0)

        for keys, slot in (("Space", self.stop_all), ("Esc", self.stop_all),
                           ("T", self.toggle_arm), ("Е", self.toggle_arm),      # second: Russian layout
                           ("1", lambda: self.frame_subject(0)), ("2", lambda: self.frame_subject(1)),
                           ("3", lambda: self.frame_subject(2))):
            QShortcut(QKeySequence(keys), self).activated.connect(slot)

        self.bridge.rig.connect(self.on_rig)
        self.bridge.frame.connect(self.on_frame)
        self.bridge.camera_error.connect(self.on_camera_error)
        self.bridge.camera_access.connect(self.on_camera_access)
        self.apply_connected(None)
        self.set_target(self.s.target_x, self.s.target_y)
        self.update_zone()
        if live:
            self.rig.start()
            QTimer.singleShot(300, lambda: vision.request_camera_access(self.bridge.camera_access.emit))
            QTimer.singleShot(600, self.rig.scan)
            self.autosave = QTimer(self)
            self.autosave.timeout.connect(self.s.save)
            self.autosave.start(5000)

    def _manual_panel(self):
        panel = theme.Card("Manual control", "Position the head before tracking. ▶ must turn the camera "
                                             "right and ▲ up: fix it with the switches if not.")
        self.manual_panel = panel
        row = QHBoxLayout()
        row.setSpacing(18)
        self.pan_stick, self.tilt_stick = theme.Stick(), theme.Stick(vertical=True)
        for stick in (self.pan_stick, self.tilt_stick):
            stick.moved.connect(lambda _: self.rig.hand(self.pan_stick.value, self.tilt_stick.value))
        for title, stick, stretch in (("Pan", self.pan_stick, 1), ("Tilt", self.tilt_stick, 0)):
            column = QVBoxLayout()
            column.addStretch(1)
            column.addWidget(stick, 0, Qt.AlignVCenter if stretch == 0 else Qt.Alignment())
            column.addWidget(theme.label(title, "muted"), 0, Qt.AlignHCenter)
            column.addStretch(1)
            row.addLayout(column, stretch)
        switches = QVBoxLayout()
        for text, key in (("Invert pan", "invert_pan"), ("Invert tilt", "invert_tilt"),
                          ("Swap pan and tilt", "swap_axes")):
            line = self.check(text, key)
            line.toggled.connect(lambda _: self.stop_all())
            line.setFixedWidth(190)
            switches.addWidget(line)
        row.addLayout(switches)
        panel.body.addLayout(row)
        self.slide_row = QWidget()                 # only while a slider or a boom is connected
        line = QHBoxLayout(self.slide_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.slide_title = theme.label("Slider", "muted")
        self.slide_minus = theme.button("◀  Toward subject")
        self.slide_plus = theme.button("Away from subject  ▶")
        self.slide_buttons = {-1: self.slide_minus, 1: self.slide_plus}
        self.slide_beat = QTimer(self)             # repeats the order while a button is held
        self.slide_beat.timeout.connect(lambda: self.rig.slide_hand(self.slide_held))
        self.slide_held = 0
        for direction, b in self.slide_buttons.items():
            b.pressed.connect(lambda d=direction: self.hold_slide(d))
            b.released.connect(lambda: self.hold_slide(0))
        line.addWidget(self.slide_title)
        line.addWidget(self.slide_minus, 1)
        line.addWidget(self.slide_plus, 1)
        panel.body.addWidget(self.slide_row)
        self.slide_row.setVisible(False)
        return panel

    # ---- tabs --------------------------------------------------------------

    def _draw_tab(self):
        self.draw_tab = DrawTab(self)
        return self.draw_tab

    def _safety_tab(self):
        self.safety_tab = SafetyTab(self)
        return self.safety_tab

    def show_tab(self, index):
        focused = QApplication.focusWidget()
        if focused is not None:
            focused.clearFocus()             # a hidden text field must not swallow Space
        self.tabs.select(index)
        self.pages.setCurrentIndex(index)

    @staticmethod
    def _page(*widgets):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 4, 0)
        box.setSpacing(12)
        for w in widgets:
            box.addWidget(w)
        box.addStretch(1)
        return page

    def _devices_tab(self):
        devices = theme.Card("Nearby devices", "Tick what should work together: one unit, or a head with another "
                                               "head or modules. Any edelkrone combination can be tried.")
        self.unit_list = QListWidget()
        self.unit_list.setFocusPolicy(Qt.NoFocus)
        self.unit_list.setMinimumHeight(150)
        devices.add(self.unit_list)
        self.scan_button = theme.button("Scan", on_click=self.rig.scan)
        self.connect_button = theme.button("Connect", "primary", self.connect_selected)
        self.disconnect_button = theme.button("Disconnect", on_click=self.rig.disconnect)
        devices.row(self.scan_button, self.connect_button, self.disconnect_button)
        self.group_label = devices.add(theme.label(wrap=True))
        devices.add(theme.label("A group cannot be split from software: it lasts while the units stay "
                                "switched on.", "muted", wrap=True))

        camera = theme.Card("Camera", "It must sit on the head and move with it.")
        self.camera_box = QComboBox()
        self.camera_box.activated.connect(
            lambda _: (setattr(self, "preferred_camera", self.camera_box.currentData()["id"]), self.update_zone()))
        camera.add(self.camera_box)
        self.camera_connect = theme.button("Connect camera", "primary", self.connect_camera)
        self.camera_disconnect = theme.button("Disconnect camera", on_click=self.disconnect_camera)
        self.camera_disconnect.setEnabled(False)
        camera.row(self.camera_connect, self.camera_disconnect)
        camera.add(theme.button("Refresh camera list", on_click=self.refresh_cameras))
        self.camera_status = camera.add(theme.label("Not connected.", "muted", wrap=True))
        about = theme.Card("About", f"edelkrone Tracker, build {BUILD}. Author: {AUTHOR}.")
        contact = about.add(theme.label(f'Questions and feedback: <a href="{CONTACT}" '
                                        f'style="color: #8ab4f8">Issues on GitHub</a>', wrap=True))
        contact.setOpenExternalLinks(True)
        contact.setTextInteractionFlags(Qt.TextBrowserInteraction)
        return self._page(devices, camera, about)

    def _tracking_tab(self):
        what = theme.Card("Subject")
        self.mode_box = QComboBox()
        self.mode_box.addItem("Whole person (farther, from any side)", "person")
        self.mode_box.addItem("Face", "face")
        self.mode_box.addItem("Object (draw a box round it in the picture)", "object")
        self.mode_box.setCurrentIndex(self.mode_box.findData(self.s.mode))
        self.preview.drawing = self.s.mode == "object"
        self.mode_box.currentIndexChanged.connect(self.change_mode)
        what.add(self.mode_box)
        self.tracker_box = QComboBox()
        self.tracker_box.addItem("Object tracker: Apple Vision (fast, any object)", "vision")
        self.tracker_box.addItem("Object tracker: ViT (better when the object turns or changes size)", "vit")
        self.tracker_box.setCurrentIndex(self.tracker_box.findData(self.s.object_tracker))
        self.tracker_box.currentIndexChanged.connect(self.change_object_tracker)
        what.add(self.tracker_box)
        what.add(theme.label("Point on the body to hold", "muted"))
        self.body_box = QComboBox()
        for text, value in (("Head", 0.1), ("Shoulders", 0.22), ("Chest", 0.28), ("Body center", 0.5)):
            self.body_box.addItem(text, value)
        self.body_box.setCurrentIndex(max(0, self.body_box.findData(self.s.body_point)))
        self.body_box.currentIndexChanged.connect(
            lambda _: setattr(self.s, "body_point", self.body_box.currentData()))
        what.add(self.body_box)
        what.add(theme.label("Several people: right-click (two fingers) the one to follow.", "muted", wrap=True))

        where = theme.Card("Position in frame", "Pick a spot here or double-click the picture.")
        grid = QGridLayout()
        grid.setSpacing(6)
        xs, ys = (1 / 3, 0.5, 2 / 3), (1 / 3, 0.5, 2 / 3)
        names = (("↖", "↑", "↗"), ("←", "Center", "→"), ("↙", "↓", "↘"))
        for row, y in enumerate(ys):
            for col, x in enumerate(xs):
                grid.addWidget(theme.button(names[row][col], on_click=lambda x=x, y=y: self.set_target(x, y)),
                               row, col)
        where.body.addLayout(grid)
        self.target_label = where.add(theme.label(role="muted"))

        lost = theme.Card("When the subject is lost")
        lost.add(self.check("Search left and right", "search_enabled"))
        lost.add(self.slider("Keep turning after it for, s", "follow_time", 0, 6, 0.5))
        lost.add(self.slider("Search speed", "search_speed", 0.05, 0.6, 0.05))
        lost.add(self.slider("Search for, s", "search_time", 5, 120, 5))
        data = theme.Card("Tracking data", "Every tracking session is written to a file: where the person was, "
                                           "what the head was told, how it moved. The report says how well it "
                                           "followed and whether pan and tilt turn the right way.")
        data.add(self.check("Record the data while tracking", "record_data"))
        self.report_button = data.add(theme.button("Report on the last session", on_click=self.show_report))
        self.report_button.setEnabled(telemetry.latest() is not None)
        data.add(theme.label(f"Files: {telemetry.FOLDER}  (the last {telemetry.KEEP} are kept)", "muted", wrap=True))
        data.add(theme.button("Learn the head from the last session", on_click=self.learn_head))
        return self._page(what, where, lost, data)

    def _motion_tab(self):
        presets = theme.Card("Preset")
        presets.row(*[theme.button(text, on_click=lambda v=values: self.preset(*v)) for text, values in (
            ("Smooth", (0.3, 0.7, 0.45, 0.08)), ("Normal", (0.5, 1.0, 0.15, 0.06)),
            ("Fast", (1.0, 1.6, 0.05, 0.05)))])

        feel = theme.Card("Response")
        for text, key, lo, hi, step, tip in (
            ("Top speed", "max_speed", 0.05, 1.0, 0.05, "Upper limit of the turning speed."),
            ("Reaction", "response", 0.2, 3.0, 0.1, "How sharply it answers an offset."),
            ("Smoothness", "smoothness", 0.0, 0.8, 0.05, "Higher: softer start and stop, but later."),
            ("Damping", "damping", 0.0, 0.5, 0.01, "Raise it if the head overshoots."),
            ("Dead zone", "deadzone", 0.0, 0.25, 0.01, "Small offsets to ignore."),
            ("Minimum speed", "min_speed", 0.0, 0.3, 0.01, "If the motor does not start at low speed."),
        ):
            w = feel.add(self.slider(text, key, lo, hi, step))
            w.setToolTip(tip)

        manual = theme.Card("Manual sticks")
        manual.add(self.slider("Head speed with a stick all the way", "hand_speed", 0.05, 1.0, 0.05))
        limits = theme.Card("Travel limits", "Measured from where tracking was switched on.")
        limits.add(self.slider("Pan, degrees", "pan_range", 10, 170, 5))
        limits.add(self.slider("Tilt, degrees", "tilt_range", 5, 60, 5))
        model = theme.Card("Head model", "The head answers about half a second late. With the model the tracker knows "
                                         "what it already told the head, so it stops on the spot instead of "
                                         "running past it, and takes on the speed of a walker. Damping and "
                                         "Look ahead are for the model being off.")
        model.add(self.check("Allow for the head's delay (recommended)", "head_model"))
        for text, key, lo, hi, step, tip in (
            ("Head speed at full command, deg/s", "head_dps", 3.0, 40.0, 0.5, "How fast the head really turns."),
            ("Delay of the head, s", "head_delay", 0.0, 1.2, 0.05, "From a command to the picture moving."),
            ("Time to get up to speed, s", "head_lag", 0.05, 1.5, 0.05, "How softly the head takes up a command."),
            ("Follow the subject's speed", "follow_path", 0.0, 1.0, 0.05, "How much of a walker's speed the head takes "
                                                                          "on at once, before an offset builds up."),
        ):
            model.add(self.slider(text, key, lo, hi, step)).setToolTip(tip)
        quality = theme.Card("Smooth and sure", "Make up for the delay of the picture and move like an operator. "
                                                "Try one at a time; the tracking report shows what helped.")
        for text, key, lo, hi, step, tip in (
            ("Look ahead, s", "lead_time", 0.0, 0.4, 0.02, "Aims this far ahead of a person who speeds up or slows "
                                                             "down. The picture is late, the head is late."),
            ("Lag fix", "lag_fix", 0.0, 1.0, 0.05, "Takes out the steady offset behind a person who walks. Too "
                                                  "much makes the head swing."),
            ("Acceleration limit (10 = none)", "max_accel", 0.5, 10.0, 0.5, "How fast the head may change its speed, "
                                                                          "per second. Low: slow, even starts and stops."),
            ("Space in front of a walker", "lead_room", 0.0, 0.2, 0.01, "The person is held a little behind their "
                                                                         "direction of travel, as a camera operator does."),
        ):
            quality.add(self.slider(text, key, lo, hi, step)).setToolTip(tip)
        quality.row(theme.button("Cinematic", on_click=lambda: self.cinematic(True)),
                    theme.button("Plain", on_click=lambda: self.cinematic(False)))
        numeric = theme.Card("Numeric follow (experimental)",
                             "The head, the slider and the focus all take absolute targets from the tracker, and the "
                             "firmware plans the way to them. With the stick the head stops for a moment at every "
                             "focus move; with targets it does not. The head answers a little later, so its delay "
                             "below is longer. The stick is used again by the manual buttons.")
        numeric.add(self.check("Follow with targets, not with the stick", "numeric_follow"))
        for text, key, lo, hi, step, tip in (
            ("Delay of the head, s", "num_delay", 0.0, 1.2, 0.05, "From a target to the head moving."),
            ("Time to catch up, s", "num_lag", 0.05, 1.5, 0.05, "How softly the head gets on to a moving target."),
            ("Smooth the target's speed, s", "num_smooth", 0.0, 1.0, 0.05, "Higher: steadier, with fewer surges, "
                                                                          "but the head answers later."),
            ("Target may run ahead, degrees", "num_lead_deg", 2.0, 20.0, 1.0, "The most the target is ahead of the "
                                                                              "head. Lower is safer, higher keeps up "
                                                                              "with a runner."),
            ("Slider speed at full command, cm/s", "slide_cm_s", 0.5, 15.0, 0.5, "How fast the slider is assumed to "
                                                                                  "go; only sets how fast its target "
                                                                                  "moves."),
        ):
            numeric.add(self.slider(text, key, lo, hi, step)).setToolTip(tip)
        hand = theme.Card("Handheld look",
                          "A slow, uneven sway on top of the tracking, as if the camera were held in the hands. It "
                          "works while tracking is on. The head cannot do a fast tremble, and has no roll. Start "
                          "small: a long lens shows even half a degree clearly.")
        hand.add(self.check("Sway like a hand-held camera", "handheld"))
        hand.add(self.slider("Amount, degrees", "handheld_amount", 0.1, 2.0, 0.1))
        hand.add(self.slider("Speed, Hz", "handheld_speed", 0.2, 1.2, 0.1))
        return self._page(presets, feel, hand, model, numeric, quality, manual, limits)

    def _slider_tab(self):
        follow = theme.Card("Follow distance")
        self.slide_follow_row = follow.add(self.check("Drive the slider to keep the distance", "slide_follow"))
        self.slide_follow_row.toggled.connect(lambda on: self.set_slide_follow(on, from_switch=True))
        follow.add(theme.button("Remember the current distance", on_click=self.tracker.reset_distance))
        follow.add(self.slider("Slider speed", "slide_speed", 0.05, 1.0, 0.05))
        follow.add(self.slider("React to a size change of", "slide_deadzone", 0.03, 0.3, 0.01))
        follow.add(self.check("Invert direction", "invert_slide"))

        move = theme.Card("Move the carriage", "Hold a button: the carriage drives while it is held. It has no "
                                               "ends here, so watch it.")
        self.rail_label = move.add(theme.label("Position: –"))
        holds = []
        for text, direction in (("Hold: toward subject", -1), ("Hold: away", 1)):
            b = theme.button(text)
            b.pressed.connect(lambda d=direction: self.hold_slide(d))
            b.released.connect(lambda: self.hold_slide(0))
            holds.append(b)
        move.row(*holds)
        move.add(self.slider("Speed of the hold buttons", "slide_hand_speed", 0.1, 1.0, 0.05))
        move.add(self.check("Swap the two directions (for a jib: which way is up)", "invert_slide_hand"))
        self.keys_card = KeysCard(self)
        self.slider_page = self._page(move, self.keys_card, follow)
        follow.setVisible(FOLLOW_SHOWN)
        return self.slider_page

    def _focus_tab(self):
        lens = theme.Card("Lens", "The lens on the focus motor. Every lens keeps its own calibration, so choosing it "
                                  "is enough: there is nothing to learn again. Lenses are added here or on the "
                                  "Safety tab.")
        self.focus_lens_combo = QComboBox()
        self.focus_lens_combo.activated.connect(self.pick_lens)
        lens.add(self.focus_lens_combo)
        lens.row(theme.button("Add a lens", on_click=lambda: self.safety_tab.add_lens()),
                 theme.button("Delete the lens", on_click=lambda: self.safety_tab.delete_lens()))
        self.lens_state = lens.add(theme.label("", "muted", wrap=True))
        lens.add(theme.button("Recalibrate this lens (start over)", on_click=self.recalibrate))

        self.focus_ring = theme.Card("Focus ring", "Press the wheel and turn it with the pointer: the further round "
                                                   "you go, the more the ring turns. Hold Shift for the finest "
                                                   "steps.")
        self.focus_dial = theme.Dial(0.0, 100.0, 20.0)
        self.focus_dial.changed.connect(lambda value: self.rig.focus_dial(value))
        self.focus_dial.released.connect(lambda: self.rig.focus_dial(self.focus_dial.value))
        self.focus_beat = QTimer(self)                 # repeats the order while the wheel is held
        self.focus_beat.timeout.connect(self.dial_beat)
        self.focus_beat.start(100)
        holder = QWidget()
        centred = QHBoxLayout(holder)
        centred.setContentsMargins(0, 0, 0, 0)
        centred.addStretch(1)
        centred.addWidget(self.focus_dial)
        centred.addStretch(1)
        self.focus_ring.add(holder)
        self.ring_map = self.focus_ring.add(theme.RingMap())
        self.ring_map.dragged.connect(self.drag_ring)
        self.focus_status = self.focus_ring.add(theme.label("Ring position: not known yet.", "muted", wrap=True))
        self.wheel_row = self.focus_ring.add(self.check("The wheel may go past the calibrated ends", "focus_free_wheel"))
        self.wheel_row.toggled.connect(lambda _: self.refresh_focus())
        self.look_label = self.focus_ring.add(theme.label("Nobody in the picture.", "muted", wrap=True))
        self.focus_dist = QDoubleSpinBox()
        self.focus_dist.setLocale(QLocale(QLocale.English))
        self.focus_dist.setDecimals(2)
        self.focus_dist.setRange(0, 100)
        self.focus_dist.setSuffix(" m  (0 = distance not known)")
        self.focus_dist.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.focus_ring.add(self.focus_dist)
        self.focus_ring.add(theme.button("The subject is in focus now", "primary", self.mark_focus))
        self.focus_ring.add(self.slider("Speed of the ring when the marker on the bar is moved, % per second",
                                        "focus_drag_rate", 5.0, 100.0, 1.0))

        calibration = theme.Card("Calibration of this lens", "Done once per lens, then it is remembered. The ends tell "
                                                             "the motor which way to turn; every point where the "
                                                             "subject is sharp makes it more exact.")
        self.cal_state = calibration.add(theme.label("", "title", wrap=True))
        calibration.add(theme.label("1. The motor turns the ring against both stops, so it knows the whole "
                                    "travel.", "muted", wrap=True))
        calibration.add(theme.button("Learn the ring (the motor sweeps end to end)", on_click=self.focus_setup))
        calibration.add(theme.label("2. Put the ring at the closest focus (turn the wheel) and press the first "
                                    "button, or at infinity and press the second. The other end is then the "
                                    "opposite stop; you see it on the bar above.", "muted", wrap=True))
        self.macro_button = theme.button("This is macro", on_click=lambda: self.focus_end("macro"))
        self.inf_button = theme.button("This is infinity", on_click=lambda: self.focus_end("inf"))
        calibration.row(self.macro_button, self.inf_button)
        self.ends_label = calibration.add(theme.label("", "title", wrap=True))
        calibration.add(theme.label("3. Put a person at some distance, turn the wheel until they are sharp and "
                                    "press \"The subject is in focus now\" (under the wheel). Step back and do it "
                                    "again, 3 or 4 times at different distances: the more points, the more exactly "
                                    "the ring lands.", "muted", wrap=True))
        self.mark_list = QListWidget()
        self.mark_list.setFixedHeight(120)
        self.mark_list.setFocusPolicy(Qt.NoFocus)
        calibration.add(self.mark_list)
        calibration.row(theme.button("Delete the chosen point", on_click=self.delete_mark),
                        theme.button("Clear the points", on_click=self.clear_marks))
        calibration.add(theme.button("Delete the calibration of this lens", on_click=self.forget_calibration))

        follow = theme.Card("Focus follows the person", "While a person is tracked, the ring is turned to where "
                                                        "their size says they are. It works while tracking is on; "
                                                        "Stop ends it.")
        self.focus_follow_row = follow.add(self.check("Follow the person with the focus", "focus_follow"))
        self.focus_follow_row.toggled.connect(lambda _: self.refresh_focus())
        follow.add(self.slider("Smoothing, s", "focus_smooth", 0.0, 2.0, 0.1))
        follow.add(self.slider("Aim ahead, s", "focus_lead", 0.0, 2.0, 0.1))
        follow.add(self.slider("Ignore changes smaller than, %", "focus_deadband", 0.2, 3.0, 0.1))
        self.follow_label = follow.add(theme.label("", "muted", wrap=True))

        self.laser_group = theme.Card("Laser", "Uses an internal SDK command, not officially supported. "
                                               "Distance cannot be read. Do not point it at eyes.")
        self.laser_button = self.laser_group.add(theme.button("Turn on for 10 seconds", on_click=self.laser))
        self.focus_cards = (self.focus_ring, calibration, follow)
        self.fill_focus_lens()
        self.refresh_focus()
        laser = [self.laser_group] if LASER_SHOWN else []
        return self._page(lens, self.focus_ring, calibration, follow, *laser)

    # ---- small controls ----------------------------------------------------

    def check(self, text, key):
        row = theme.SwitchRow(text, getattr(self.s, key))
        row.toggled.connect(lambda on: setattr(self.s, key, on))
        return row

    def slider(self, text, key, lo, hi, step):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        head = QHBoxLayout()
        number = theme.label(role="muted")
        head.addWidget(theme.label(text))
        head.addStretch(1)
        head.addWidget(number)
        s = theme.Slider(Qt.Horizontal)
        s.setRange(0, round((hi - lo) / step))
        s.setFocusPolicy(Qt.NoFocus)
        s.setCursor(Qt.PointingHandCursor)
        digits = 0 if step >= 1 else 1 if step >= 0.1 else 2

        def moved(n):
            value = round(lo + n * step, 3)
            setattr(self.s, key, value)
            number.setText(f"{value:.{digits}f}")

        s.setValue(round((getattr(self.s, key) - lo) / step))
        number.setText(f"{getattr(self.s, key):.{digits}f}")
        s.valueChanged.connect(moved)
        v.addLayout(head)
        v.addWidget(s)
        self.sliders[key] = (s, lo, step)
        return w

    def cinematic(self, on):
        """Unhurried starts and stops, a little space in front of a walker; Plain goes back to neutral."""
        for key, value in (("max_accel", 2.0 if on else 10.0), ("lead_room", 0.06 if on else 0.0),
                           ("smoothness", 0.3 if on else 0.15), ("lead_time", 0.1)):
            s, lo, step = self.sliders[key]
            s.setValue(round((value - lo) / step))

    def preset(self, max_speed, response, smoothness, deadzone):
        for key, value in (("max_speed", max_speed), ("response", response),
                           ("smoothness", smoothness), ("deadzone", deadzone)):
            s, lo, step = self.sliders[key]
            s.setValue(round((value - lo) / step))

    # ---- actions -----------------------------------------------------------

    def frame_subject(self, index):
        """Left third / center / right third. Thirds keep the current height."""
        x = FRAMING[index][1]
        self.set_target(x, 0.5 if index == 1 else self.s.target_y)

    def set_target(self, x, y):
        self.s.target_x, self.s.target_y = min(0.9, max(0.1, x)), min(0.9, max(0.1, y))
        tx, ty = self.s.target_x, self.s.target_y
        near = lambda a, b: abs(a - b) < 0.02
        self.framing.select(0 if near(tx, 1 / 3) else 2 if near(tx, 2 / 3)
                            else 1 if near(tx, 0.5) and near(ty, 0.5) else -1)
        if hasattr(self, "target_label"):
            of = "" if self.preview.frame == (0.0, 0.0, 1.0, 1.0) else " of the camera's frame"
            self.target_label.setText(f"Now: {tx:.0%} across, {ty:.0%} down{of}")
        self.preview.update()

    # ---- focus ---------------------------------------------------------------

    def drag_ring(self, percent):
        if not self.rig.focus_ready:
            self.say("Learn the ring first.")
            self.ring_map.goal = None
            return
        self.rig.focus_drag(percent)

    def dial_beat(self):
        """While the wheel is held the order is repeated, so that the ring keeps to where the wheel is."""
        if self.focus_dial.held:
            if not self.isActiveWindow():
                self.focus_dial.release()
            else:
                self.rig.focus_dial(self.focus_dial.value)

    def fill_focus_lens(self):
        self.focus_lens_combo.blockSignals(True)
        self.focus_lens_combo.clear()
        for item in self.s.lenses:
            self.focus_lens_combo.addItem(item["name"])
        self.focus_lens_combo.setCurrentText(self.s.lens_name)
        self.focus_lens_combo.blockSignals(False)

    def pick_lens(self, index):
        lenslib.choose_lens(self.s, self.s.lenses[index]["name"])
        self.lens_changed()

    def lens_changed(self):
        """Another lens is chosen, added or deleted: every place that shows it follows."""
        self.rig.lens_changed()
        self.safety_tab.fill()
        self.fill_focus_lens()
        self.s.save()
        self.update_zone()
        self.refresh_focus()

    @staticmethod
    def not_driven(info):
        """A line for equipment that connects but that the app cannot move yet."""
        parts = " ".join([info["name"], *info["modules"]]).lower()
        what = [w for w, there in (("the jib arm", any(a.startswith("jib_") for a in info["axes"])),
                                   ("the dolly", "dolly" in parts)) if there]
        return f"<br>This app does not move {' and '.join(what)} yet." if what else ""

    def has_lens(self):
        """A calibration belongs to a lens, so there has to be one."""
        if lenslib.current_lens(self.s) is None:
            self.say("Add your lens first (\"Add a lens\").")
            return False
        return True

    def current_look(self):
        """What the subject looks like now: (size in the picture, the phone's lens position)."""
        size = self.tracker.size_frac if self.tracker.size_ok else None
        lens = self.camera.lens if self.camera else None
        return size, lens

    def mark_focus(self):
        if not self.has_lens():
            return
        size, lens = self.current_look()
        if size is None and lens is None:
            QMessageBox.information(self, "Subject in focus", "Nobody is tracked, and the phone says nothing about "
                                    "its focus. Connect the camera and let it see the person (the whole body, not "
                                    "cut off by the frame).")
            return
        logging.info("focus calibration: point pressed (size %s, ring ready: %s)", size, self.rig.focus_ready)
        if not self.rig.focus_ready:
            self.say("Learn the lens first.")
            return
        self.pending_look = (size, lens, self.focus_dist.value() or None)
        self.rig.focus_read("mark")

    def focus_end(self, which):
        if not self.has_lens():
            return
        logging.info("focus calibration: %s pressed (ring ready: %s)", which, self.rig.focus_ready)
        if not self.rig.focus_ready:
            self.say("Learn the lens first.")
            return
        self.rig.focus_read(which)

    def on_focus_read(self, name, percent):
        logging.info("focus calibration: %s read at %.1f %% (lens %s)", name, percent, self.s.lens_name)
        if name == "mark":
            size, lens, dist = getattr(self, "pending_look", (None, None, None))
            self.s.focus_marks = [*self.s.focus_marks, focus.Mark(percent, size or 0.0, lens, dist).to_dict()]
            self.say(f"Marked: ring at {percent:.0f} %.")
        elif name in ("macro", "inf"):
            macro, inf = lenslib.set_end(self.s, name, percent)
            self.say(f"{'Macro' if name == 'macro' else 'Infinity'} is at {percent:.0f} %; "
                     f"the other end is {inf if name == 'macro' else macro:.0f} %.")
        self.s.save()
        self.refresh_focus()

    def recalibrate(self):
        """Starts the lens's calibration over: forgets its ends and points and has the motor sweep the ring."""
        if not self.has_lens():
            return
        have = lenslib.summary(lenslib.current_lens(self.s))
        if not self.rig.device:
            self.say("Connect the head with the focus motor first.")
            return
        if self.confirm(f"Start the calibration of {self.s.lens_name} over? Its ends and points ({have}) are "
                        f"deleted and the motor sweeps the ring from end to end (10–25 seconds). Keep hands off "
                        f"the ring."):
            logging.info("focus calibration: recalibrate %s", self.s.lens_name)
            lenslib.clear_calibration(self.s)
            self.s.save()
            self.refresh_focus()
            self.rig.focus_setup()

    def forget_calibration(self):
        if not self.has_lens():
            return
        have = lenslib.summary(lenslib.current_lens(self.s))
        if self.confirm(f"Delete the focus calibration of {self.s.lens_name} ({have})? The lens itself stays."):
            lenslib.clear_calibration(self.s)
            self.s.save()
            self.refresh_focus()

    def delete_mark(self):
        row = self.mark_list.currentRow()
        if 0 <= row < len(self.s.focus_marks):
            self.s.focus_marks = [m for i, m in enumerate(self.s.focus_marks) if i != row]
            self.s.save()
            self.refresh_focus()

    def clear_marks(self):
        self.s.focus_marks = []
        self.s.save()
        self.refresh_focus()

    def refresh_focus(self):
        s = self.s
        lenslib.store_calibration(s)                  # the lens in use shows what is in the working copy
        fmt = lambda v: "not marked" if v is None else f"{v:.0f} %"
        self.ends_label.setText(f"Macro: {fmt(s.focus_macro_pct)}   ·   Infinity: {fmt(s.focus_inf_pct)}")
        self.mark_list.clear()
        marks = focus.marks_of(s)
        for m in marks:
            text = f"ring {m.percent:.0f} %"
            if m.size:
                text += f"  ·  size {m.size:.2f}"
            if m.distance:
                text += f"  ·  {m.distance:g} m"
            self.mark_list.addItem(text)
        ends = s.focus_macro_pct is not None and s.focus_inf_pct is not None
        self.ring_map.set_data(s.focus_macro_pct, s.focus_inf_pct, [m.percent for m in marks], self.focus_pct)
        self.macro_button.setText("This is macro" + (f"   ✓ {s.focus_macro_pct:.0f} %" if s.focus_macro_pct is not None else ""))
        self.inf_button.setText("This is infinity" + (f"   ✓ {s.focus_inf_pct:.0f} %" if s.focus_inf_pct is not None else ""))
        if not ends and not marks:
            state = "Not calibrated yet."
        else:
            quality = ("the ring stays at that point: add points at other distances so that it follows"
                       if len(marks) == 1 else "no points yet" if not marks else
                       "rough: add points where the subject is sharp" if len(marks) < 3 else
                       "good" if len(marks) < 4 else "precise")
            state = f"{'Ends marked' if ends else 'Ends not marked'}, {len(marks)} point{'s' if len(marks) != 1 else ''}: {quality}."
        self.cal_state.setText(f"{s.lens_name}: {state}" if s.lens_name else "No lens yet: press \"Add a lens\" above.")
        ready = self.rig.focus_ready
        self.lens_state.setText(f"Calibration: {lenslib.summary(lenslib.current_lens(s))}.  " +
                                ("The motor knows the ring." if ready else
                                 "The motor does not know the ring yet: press \"Learn the ring\" below "
                                 "(after switching the unit on, or after putting on another lens)."))
        low, high = 0.0, 100.0
        if ends and not s.focus_free_wheel:
            low, high = sorted((s.focus_macro_pct, s.focus_inf_pct))
        self.focus_dial.set_range(low, high)
        self.ring_map.set_limits(low, high)
        self.ring_map.setEnabled(ready)
        self.focus_dial.setEnabled(ready)
        if self.focus_pct is not None:
            self.focus_dial.set_value(self.focus_pct)
        why = focus.problem(s, "size")
        if not ready:
            note = "Learn the ring first (Calibration, below)."
        elif why:
            note = why
        elif s.focus_follow:
            note = "Following: the ring is turned while a person is tracked."
        else:
            note = "The calibration is enough. Switch the following on."
        self.follow_label.setText(note)

    def update_look(self):
        size, lens = self.current_look()
        parts = [f"size {size:.2f} of the picture" if size else "no whole person in the picture"]
        if lens is not None:
            parts.append(f"phone lens {lens:.2f}")
        self.look_label.setText("Now: " + "  ·  ".join(parts))
        if self.s.focus_follow and self.camera is not None and self.camera.focus_note:
            ring = "" if self.focus_pct is None else f"  Ring now: {self.focus_pct:.0f} %."
            self.follow_label.setText(self.camera.focus_note + ring)

    def set_slide_follow(self, on, from_switch=False):
        """Does the slider (or the boom) take part in tracking? Off: only the head follows the person."""
        self.s.slide_follow = on
        self.slide_choice.select(0 if on else 1)
        if not from_switch:
            row = self.slide_follow_row.switch
            row.blockSignals(True)
            row.setChecked(on)
            row.blockSignals(False)
        self.tracker.reset_distance()
        self.say("The slider follows the person." if on else "The slider stays where it is; only the head follows.")

    def learn_head(self):
        """Put the delay, the lag and the speed measured in the last session into the head model."""
        path = telemetry.latest()
        if path is None or self.recorder.active:
            self.say("Stop tracking first: the head is learned from a finished session.")
            return
        try:
            head = telemetry.head_response(telemetry.load(path))
        except Exception:
            logging.exception("learn head")
            head = None
        if not head or not any(k in head for k in ("pan", "tilt")):
            QMessageBox.information(self, "Learn the head", "That session has too little movement to tell. Track "
                                    "someone who walks about for half a minute and try again.")
            return
        speeds = [head[k] for k in ("pan", "tilt") if k in head]
        delay_key, lag_key = ("num_delay", "num_lag") if self.s.numeric_follow else ("head_delay", "head_lag")
        for key, value in (("head_dps", sum(speeds) / len(speeds)), (delay_key, head["delay"]), (lag_key, head["lag"])):
            slider, lo, step = self.sliders[key]
            slider.setValue(round((value - lo) / step))
        self.say(f"Head model: {getattr(self.s, delay_key):.2f} s delay, {getattr(self.s, lag_key):.2f} s lag, "
                 f"{self.s.head_dps:.0f} deg/s.")

    def show_report(self):
        path = self.recorder.path if self.recorder.path and not self.recorder.active else telemetry.latest()
        if path is None or self.recorder.active:
            self.say("Stop tracking first: the report is about a finished session.")
            return
        try:
            text = telemetry.report(path)
        except Exception as e:
            logging.exception("report")
            text = f"The report could not be made: {type(e).__name__}: {e}"
        QMessageBox.information(self, "Tracking report", text)

    def change_mode(self, _):
        self.stop_all()
        self.s.mode = self.mode_box.currentData()
        self.preview.drawing = self.s.mode == "object"
        self.preview.setCursor(Qt.CrossCursor)
        self.tracker.reset()

    def change_object_tracker(self, _):
        self.s.object_tracker = self.tracker_box.currentData()
        if self.s.object_tracker == "vit" and vision.vit_model_path() is None:
            self.say(f"The ViT model file ({vision.VIT_MODEL}) is not in tracker_app/models: Apple Vision is used until it is.")
        self.stop_all()
        self.tracker.reset()
        self.say("Draw the box round the object again.")

    def select_object(self, x, y, w, h):
        if self.camera is None:
            return
        self.stop_all()
        self.tracker.reset()
        self.camera.chosen = (x, y, w, h)
        logging.info("object chosen: %.0f,%.0f %.0fx%.0f", x, y, w, h)
        self.say("Following the thing you drew a box round. Press Start tracking.")

    def update_zone(self):
        """Recomputes the safety zone: the shooting camera's lens against the phone's view."""
        info = self.camera_info or {}               # the camera connected now, not the one chosen in the list
        image = self.preview.image
        self.frame_aspect = image.width() / image.height() if image else 16 / 9
        lens, phone_h = self.safety_tab.refresh(info.get("model"), self.frame_aspect, self.camera_info is not None)
        self.preview.zone = (lens, phone_h, self.safety_tab.caption()) if lens.valid and phone_h > 0 else None
        z = None
        if self.s.zone_on and lens.valid and phone_h > 0:
            z = optics.zone(lens, phone_h, self.frame_aspect, self.s.zone_shift_x / 100, -self.s.zone_shift_y / 100,
                            self.s.zone_scale)
        self.preview.frame = self.tracker.frame = optics.frame_box(z, self.s.frame_in_zone)
        if phone_h > 0:         # half the picture in degrees: the head model works in degrees
            half = math.radians(phone_h) / 2
            self.tracker.half = (phone_h / 2, math.degrees(math.atan(math.tan(half) / self.frame_aspect)))
        if self.preview.adjust and not self.preview.zone_shown():
            self.safety_tab.set_adjusting(False)
        self.preview.update()

    def set_zone_adjustment(self, shift_x, shift_y, scale):
        """From the mouse on the picture (or Reset): the sliders hold the numbers."""
        for key, value in (("zone_shift_x", shift_x), ("zone_shift_y", shift_y), ("zone_scale", scale)):
            slider, low, step = self.sliders[key]
            slider.setValue(round((min(slider.maximum() * step + low, max(low, value)) - low) / step))

    def refresh_cameras(self):
        """Fills the list with what macOS sees. Opens nothing: a phone is only woken by Connect camera."""
        try:
            cameras = vision.list_cameras()
        except Exception as e:
            self.say(f"The camera list is not available: {e}")
            return None
        ids = [c["id"] for c in cameras]
        if self.camera and self.camera_id not in ids:
            logging.info("camera gone")
            self.disconnect_camera(LOST_CAMERA)
        shown = [self.camera_box.itemData(i) for i in range(self.camera_box.count())]
        if cameras != shown and not self.camera_box.view().isVisible():
            self.camera_box.clear()
            for c in cameras:
                self.camera_box.addItem(c["name"], c)
            phone = next((i for i, c in enumerate(cameras) if "iPhone" in c["name"]), 0)
            self.camera_box.setCurrentIndex(
                ids.index(self.preferred_camera) if self.preferred_camera in ids else phone)
        self.show_camera_status(cameras)
        self.update_zone()
        return cameras

    def show_camera_status(self, cameras):
        if self.camera:
            name = next((c["name"] for c in cameras if c["id"] == self.camera_id), "camera")
            text = f"Connected: {name}"
        elif any("iPhone" in c["name"] for c in cameras):
            text = "Not connected. iPhone is available."
        else:
            text = "Not connected. No iPhone in sight: plug it in or bring it near, unlocked."
        self.camera_status.setText(text)

    def connect_camera(self):
        chosen = self.camera_box.currentData()
        if chosen:
            self.preferred_camera = chosen["id"]
        cameras = self.refresh_cameras()     # OpenCV numbers shift when cameras come and go
        if not cameras:
            self.say("No camera found.")
            return
        camera = next((c for c in cameras if chosen and c["id"] == chosen["id"]), None)
        if camera is None:
            self.say(f"{chosen['name']} is gone. Choose a camera again." if chosen else "Choose a camera.")
            return
        self.disconnect_camera()
        self.s.camera_id = self.camera_id = camera["id"]
        self.camera_info = camera
        self.update_zone()                   # the model of this phone, found as it is connected
        logging.info("camera connect: %s", camera["name"])
        self.preview.message = "Opening the camera…"
        self.preview.update()
        self.camera = CameraThread(camera["index"], self.s, self.tracker, self.rig, self.bridge, self.recorder)
        self.camera.name = camera["name"]
        self.camera.start()
        self.camera_disconnect.setEnabled(True)
        self.show_camera_status(cameras)

    def disconnect_camera(self, message=NO_CAMERA):
        """Stops tracking and lets go of the camera."""
        if self.rig.drawing:
            self.rig.disarm()                # a drawing does not use this camera: let it finish
        else:
            self.stop_all()
        if self.camera:
            self.camera.running = False
            self.camera.join(timeout=3.0)
            self.camera = None
        self.tracker.reset()
        self.camera_info = None
        if hasattr(self, "safety_tab"):
            self.safety_tab.set_adjusting(False)
        self.preview.image, self.preview.boxes, self.preview.view = None, [], None
        if hasattr(self, "safety_tab"):
            self.update_zone()               # no camera: no phone model
        self.preview.message = message
        self.preview.update()
        self.camera_disconnect.setEnabled(False)
        self.camera_status.setText("Not connected.")
        self.fps_badge.setText("– fps")
        self.badge(self.state_badge, "Tracking off", theme.MUTED_FG)

    def connect_selected(self):
        chosen = [self.unit_list.item(i).data(Qt.UserRole) for i in range(self.unit_list.count())
                  if self.unit_list.item(i).checkState() == Qt.Checked]
        why_not = grouping.problem(chosen)
        if why_not:
            self.say(why_not)
            self.group_label.setText(why_not)
            return
        main, others = grouping.split(chosen)
        modules = [u["mac"] for u in others]
        self.s.head_mac, self.s.module_macs = main["mac"], modules
        self.say("Connecting to " + " + ".join(u["name"] for u in [main, *others]) + "…")
        self.rig.connect(main["mac"], modules)

    def toggle_arm(self):
        if self.rig.armed:
            self.stop_all()
        elif self.camera is None or self.preview.image is None:
            self.say("No picture from the camera: tracking stays off.")
        else:
            self.tracker.reset_distance()
            self.rig.arm()

    def hold_slide(self, direction):
        """A slider button went down (-1, +1) or up (0). Drives while held."""
        self.slide_held = direction
        if direction:
            self.rig.slide_hand(direction)
            self.slide_beat.start(100)
        else:
            self.slide_beat.stop()
            self.rig.slide_hand(0)

    def is_crane(self, info):
        text = " ".join([info["name"], *info["modules"]]).lower()
        return "jib" in text

    def stop_all(self):
        self.hold_slide(0)
        self.focus_dial.release()
        for stick in (self.pan_stick, self.tilt_stick):
            stick.release()
        self.rig.stop()

    def focus_setup(self):
        if not self.has_lens():
            return
        logging.info("focus calibration: learn the ring pressed")
        if self.confirm("The motor will sweep the lens from end to end (10–25 seconds), even if the unit already "
                        "knows a lens. Keep hands off the ring. Start?"):
            self.rig.focus_setup()

    def laser(self):
        if self.confirm("The laser will be on for 10 seconds. Is it pointed away from people and mirrors?"):
            self.rig.laser()

    def warn(self, text):
        QMessageBox.warning(self, "edelkrone Tracker", text)

    def confirm(self, text):
        return QMessageBox.question(self, "edelkrone Tracker", text) == QMessageBox.Yes

    def say(self, text):
        self.statusBar().showMessage(text, 9000)

    # ---- messages from the workers ----------------------------------------

    def badge(self, widget, text, colour):
        widget.setText(f'<span style="color:{colour}">●</span>&nbsp; {text}')

    def on_frame(self, image, boxes, view, fps):
        if self.camera is None:          # a late frame after Disconnect camera
            return
        self.camera.pending = False
        self.preview.armed = self.rig.armed
        self.preview.show_frame(image, boxes, view)
        self.update_look()
        if abs(image.shape[1] / image.shape[0] - self.frame_aspect) > 0.01:      # the first picture, or another shape
            self.update_zone()
        if not self.camera.live and time.time() - self.camera.started > WAIT_HINT_AFTER:
            self.preview.message = NOT_LIVE + ("\n\n" + SONY_HINT if "Sony" in self.camera.name else "")
        if self.rig.armed:
            self.badge(self.state_badge, STATE_TEXT.get(view.state, view.state),
                       STATE_COLOUR.get(view.state, theme.MUTED_FG))
        else:
            self.badge(self.state_badge, "Tracking off", theme.MUTED_FG)
        self.fps_badge.setText(f"{fps:.0f} fps")

    def on_camera_access(self, granted):
        logging.info("camera access: %s", granted)
        if granted:
            self.refresh_cameras()
            self.camera_watch = QTimer(self)        # a phone that shows up appears in the list
            self.camera_watch.timeout.connect(self.refresh_cameras)
            self.camera_watch.start(2000)
        else:
            self.on_camera_error("No camera access. Allow it in System Settings → Privacy & Security → "
                                 "Camera → edelkrone Tracker, then restart the app.")

    def on_camera_error(self, text):
        logging.error("camera: %s", text)
        self.disconnect_camera(text)

    def on_rig(self, kind, data):
        if kind in ("error", "connected", "disconnected", "armed", "units"):
            logging.info("rig %s: %s", kind, data)
        if kind == "units":
            self.show_units(data)
        elif kind == "connected":
            self.apply_connected(data)
            self.say(f"Connected: {data['name']}")
        elif kind == "disconnected":
            self.apply_connected(None)
        elif kind == "armed":
            self.arm_button.setText("Pause tracking  (T)" if data else "Start tracking  (T)")
            self.preview.armed = data
            if data and self.s.record_data:
                path = self.recorder.start(self.s)
                logging.info("tracking record: %s", path)
            elif not data and self.recorder.active:
                self.recorder.stop()
                self.report_button.setEnabled(True)
        elif kind == "keys":
            self.keys_card.on_progress(data)
        elif kind == "keys_done":
            logging.info("rig keys_done: %s", data)
            self.keys_card.on_done(data)
        elif kind == "status":
            self.show_slide_problem(data.get("slide_problem"))
            self.keys_card.on_position(data["slide"])
            where = "unknown" if data["slide"] is None else f"{data['slide']:.1f} cm"
            self.rail_label.setText(f"Position: {where}")
        elif kind == "obstacle":
            self.hold_slide(0)                   # the release may be lost to the message box
            logging.info("rig obstacle: %s", data)
            self.keys_card.status.setText(data)
            self.say(data)
            self.warn(data)
        elif kind == "focus":
            self.focus_pct = data
            self.focus_dial.set_value(data)
            self.focus_status.setText(f"Ring position: {data:.0f} %")
            self.refresh_focus()
            self.say(f"Focus: {data:.0f} %")
        elif kind == "focus_sweep":
            self.focus_status.setText("Learning the ring: the motor is sweeping the lens end to end…" if data
                                      else "Ring position: reading…")
            self.say("The motor is sweeping the lens (10–25 seconds). Do not touch the ring." if data
                     else "The ring is learned.")
        elif kind == "focus_pos":
            self.focus_pct = data
            self.focus_status.setText(f"Ring position: {data:.0f} %")
            self.refresh_focus()
        elif kind == "focus_read":
            self.on_focus_read(*data)
        elif kind == "laser":
            self.say("Laser on" if data else "Laser off")
        elif kind == "draw":
            self.draw_tab.on_progress(data)
        elif kind == "draw_done":
            logging.info("rig draw_done: %s", data)
            self.draw_tab.on_done(data)
        elif kind == "busy":
            busy = bool(data)
            self.scan_button.setEnabled(not busy)
            self.connect_button.setEnabled(not busy)
            self.scan_button.setText("Scanning…" if data == "scan" else "Scan")
        elif kind == "say":
            self.say(str(data))
            self.tracker_box.setCurrentIndex(self.tracker_box.findData(self.s.object_tracker))
        elif kind == "error":
            text = str(data)
            if "could not start the scan" in text:
                text = ("Bluetooth is not answering. Allow access in the macOS dialog (or System Settings → "
                        "Privacy & Security → Bluetooth), then press Scan.")
            self.say(text)
            self.group_label.setText(text)

    def show_slide_problem(self, text):
        """Said under the picture, and once in the log, while the slider cannot be driven."""
        text = text or ""
        if text == self.slide_warning.text():
            return
        self.slide_warning.setText(text)
        self.slide_warning.setVisible(bool(text))
        if text:
            logging.info("slider: %s", text)
            self.say(text)

    def show_units(self, units):
        self.unit_list.clear()
        ticked = grouping.suggested(units, {self.s.head_mac, *self.s.module_macs})
        for u in sorted(units, key=lambda u: (not u["head"], bool(u.get("tilted")))):
            signal = "" if u["signal"] is None else f" · {u['signal']} dBm"
            group = f" · {u['layout']}" if grouping.is_grouped(u) else ""
            joined = f" + {', '.join(u['modules'])}" if u["modules"] else ""
            item = QListWidgetItem(f"{u['name']}{joined}\n{grouping.role(u)}{signal}{group} · {u['mac']}")
            item.setData(Qt.UserRole, u)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if u["mac"] in ticked else Qt.Unchecked)
            self.unit_list.addItem(item)
        if not units:
            self.say("No devices found. Switch them on and close the edelkrone app on your phone.")
        if self.info is None and grouping.advice(units):
            self.group_label.setText(grouping.advice(units))

    def apply_connected(self, info):
        self.info = info
        axes = info["axes"] if info else []
        if info:
            modules = ", ".join(info["modules"]) or "no modules"
            self.group_label.setText(f"<b>{info['name']}</b> · {modules}<br>Axes: {', '.join(axes)}{self.not_driven(info)}")
            self.badge(self.device_badge, info["name"] + (" + slider" if "slide" in axes else ""), theme.GREEN)
        else:
            self.group_label.setText("Nothing is connected.")
            self.badge(self.device_badge, "Not connected", theme.MUTED_FG)
        self.disconnect_button.setEnabled(bool(info))
        self.pan_stick.setEnabled("pan" in axes)
        self.tilt_stick.setEnabled("tilt" in axes)
        self.slider_page.setEnabled("slide" in axes)
        self.keys_card.clear()                   # the points live as long as this connection
        crane = bool(info and self.is_crane(info))
        self.slide_row.setVisible("slide" in axes)
        self.slide_mode.setVisible(FOLLOW_SHOWN and "slide" in axes)
        self.slide_mode_title.setText("Boom in tracking" if crane else "Slider in tracking")
        self.slide_title.setText("Boom" if crane else "Slider")
        self.slide_minus.setText("▼  Down" if crane else "◀  Toward subject")
        self.slide_plus.setText("▲  Up" if crane else "Away from subject  ▶")

        for card in self.focus_cards:
            card.setEnabled(bool(info and info["focus"]))
        self.laser_group.setEnabled(bool(info and info["laser"]))
        self.draw_tab.set_device(info)

    def closeEvent(self, event):
        self.stop_all()
        self.recorder.stop()
        if self.camera:
            self.camera.running = False
            self.camera.join(timeout=3.0)
        if self.live:
            self.rig.close()
            self.s.save()
        event.accept()


def selftest():
    """Checks that everything the app needs is inside the bundle. No camera, no Bluetooth."""
    import bleak  # noqa: F401
    import edelkrone
    from edelkrone.protocol._generated.head_module import LibHeadModuleMk2TargetLearnArgument  # noqa: F401
    if sys.platform == "darwin":
        import bleak.backends.corebluetooth.client  # noqa: F401
        import bleak.backends.corebluetooth.scanner  # noqa: F401
    blank = np.zeros((720, 1280, 3), np.uint8)
    print("sdk", edelkrone.__version__)
    print("cameras", [c["name"] for c in vision.list_cameras()])
    print("person detector", vision.PersonDetector()(blank))
    face = vision.FaceDetector()
    assert not face.front.empty() and not face.profile.empty(), "face data missing"
    print("face detector", face(blank))
    print("OK")


def main():
    if "--selftest" in sys.argv:
        selftest()
        return
    LOG.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG, level=logging.INFO, format="%(asctime)s %(message)s")
    sys.excepthook = lambda *e: logging.error("unhandled", exc_info=e)
    app = QApplication(sys.argv)
    app.setApplicationName("edelkrone Tracker")
    theme.apply(app)
    window = Window(Settings.load())
    window.show()
    window.raise_()
    code = app.exec()
    window.rig.stop()
    sys.exit(code)


if __name__ == "__main__":
    main()

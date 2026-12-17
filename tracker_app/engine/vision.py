"""Cameras and detectors."""
from __future__ import annotations

import cv2


def request_camera_access(done):
    """Calls done(True/False). Must be called from the main thread so macOS can show its question."""
    import AVFoundation as AV

    status = AV.AVCaptureDevice.authorizationStatusForMediaType_(AV.AVMediaTypeVideo)
    if status == 3:                      # authorized
        done(True)
    elif status == 0:                    # not asked yet
        def answered(granted):
            done(bool(granted))         # the macOS block is void: returning anything aborts the app
        AV.AVCaptureDevice.requestAccessForMediaType_completionHandler_(AV.AVMediaTypeVideo, answered)
    else:
        done(False)


def list_cameras() -> list[dict]:
    """Cameras in the order OpenCV numbers them (sorted by unique id)."""
    import AVFoundation as AV

    devices = list(AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo))
    devices += list(AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeMuxed))
    devices.sort(key=lambda d: str(d.uniqueID()))
    return [{"index": i, "id": str(d.uniqueID()), "name": str(d.localizedName()), "model": str(d.modelID() or "")}
            for i, d in enumerate(devices)]


def lens_state(unique_id: str) -> dict:
    """What a camera reports about its focus: lensPosition (0 near .. 1 far), the mode, whether it is moving.
    Each value is a number or a text saying why it is not there. Read-only."""
    import AVFoundation as AV

    device = AV.AVCaptureDevice.deviceWithUniqueID_(unique_id)
    out = {}
    if device is None:
        return {"error": "camera not found"}
    for name in ("lensPosition", "focusMode", "isAdjustingFocus"):
        try:
            value = getattr(device, name)()
            out[name] = float(value) if name == "lensPosition" else int(value)
        except Exception as e:
            out[name] = f"n/a ({type(e).__name__})"
    return out


class FaceDetector:
    def __init__(self):
        load = lambda n: cv2.CascadeClassifier(cv2.data.haarcascades + n)
        self.front = load("haarcascade_frontalface_default.xml")
        self.profile = load("haarcascade_profileface.xml")

    def __call__(self, frame):
        h, w = frame.shape[:2]
        k = 480.0 / w
        gray = cv2.cvtColor(cv2.resize(frame, None, fx=k, fy=k), cv2.COLOR_BGR2GRAY)
        found = list(self.front.detectMultiScale(gray, 1.1, 5, minSize=(30, 30)))
        if not found:
            found = list(self.profile.detectMultiScale(gray, 1.1, 7, minSize=(30, 30)))
        if not found:            # the other profile: search the mirrored picture
            found = [(gray.shape[1] - x - fw, y, fw, fh) for x, y, fw, fh in
                     self.profile.detectMultiScale(cv2.flip(gray, 1), 1.1, 7, minSize=(30, 30))]
        return [tuple(float(v) / k for v in r) for r in found]


class ObjectTracker:
    """Follows anything the person drew a box round, with Apple's Vision tracker: no model, no names, it only
    keeps to the patch it was shown. Gives one box per frame, or none once it has lost the thing."""

    LOST_BELOW = 0.3

    def __init__(self):
        import Vision

        self.V = Vision
        self.handler = Vision.VNSequenceRequestHandler.alloc().init()
        self.obs = None

    def start(self, frame_size, box):
        """box: x, y, w, h in picture pixels; frame_size: (w, h)."""
        from Foundation import NSMakeRect

        w, h = frame_size
        x, y, bw, bh = box
        rect = NSMakeRect(x / w, 1 - (y + bh) / h, bw / w, bh / h)
        self.obs = self.V.VNDetectedObjectObservation.observationWithBoundingBox_(rect)
        self.handler = self.V.VNSequenceRequestHandler.alloc().init()

    def clear(self):
        self.obs = None

    def __call__(self, frame):
        if self.obs is None:
            return []
        import objc
        from Foundation import NSData

        h, w = frame.shape[:2]
        small = cv2.resize(frame, (960, round(h * 960 / w)))
        with objc.autorelease_pool():
            raw = cv2.imencode(".jpg", small)[1].tobytes()
            data = NSData.dataWithBytes_length_(raw, len(raw))
            request = self.V.VNTrackObjectRequest.alloc().initWithDetectedObjectObservation_(self.obs)
            request.setTrackingLevel_(self.V.VNRequestTrackingLevelAccurate)
            ok, _ = self.handler.performRequests_onImageData_error_([request], data, None)
            found = (request.results() or []) if ok else []
            if not found or found[0].confidence() < self.LOST_BELOW:
                self.obs = None                       # lost: it has to be shown again
                return []
            self.obs = found[0]
            r = self.obs.boundingBox()
            return [(r.origin.x * w, (1 - r.origin.y - r.size.height) * h, r.size.width * w, r.size.height * h)]


VIT_MODEL = "object_tracking_vittrack_2023sep.onnx"


def vit_model_path():
    """Where the ViT tracker's model file is: next to the code, or in the app bundle. None if it is not there."""
    import os
    import sys

    here = os.path.dirname(os.path.abspath(__file__))
    roots = [os.path.join(os.path.dirname(here), "models"), os.path.join(getattr(sys, "_MEIPASS", ""), "models")]
    for root in roots:
        path = os.path.join(root, VIT_MODEL)
        if os.path.isfile(path):
            return path
    return None


class VitTracker:
    """OpenCV's TrackerVit (a small vision transformer): follows a patch picked by hand, copes better than
    Apple's with a change of size and with a turning object. Same interface as ObjectTracker."""

    LOST_BELOW = 0.35

    def __init__(self):
        path = vit_model_path()
        if path is None:
            raise FileNotFoundError(f"the model file {VIT_MODEL} is not in the models folder")
        self.path = path
        self.tracker = None

    def start(self, frame_size, box):
        self._box = box
        self.tracker = None
        self._pending = True

    def clear(self):
        self.tracker = None
        self._pending = False

    def _make(self, frame):
        params = cv2.TrackerVit_Params()
        params.net = self.path
        tracker = cv2.TrackerVit_create(params)
        tracker.init(frame, tuple(int(round(v)) for v in self._box))
        self.tracker = tracker

    def __call__(self, frame):
        if getattr(self, "_pending", False):
            self._pending = False
            self._make(frame)
        if self.tracker is None:
            return []
        ok, box = self.tracker.update(frame)
        if not ok or self.tracker.getTrackingScore() < self.LOST_BELOW:
            self.tracker = None                       # lost: it has to be shown again
            return []
        return [tuple(float(v) for v in box)]


class PersonDetector:
    """Apple's Vision framework: whole people, from any side, no model download."""

    def __init__(self):
        import Vision

        self.V = Vision
        self.request = Vision.VNDetectHumanRectanglesRequest.alloc().init()
        self.request.setUpperBodyOnly_(False)

    def __call__(self, frame):
        import objc
        from Foundation import NSData

        h, w = frame.shape[:2]
        small = cv2.resize(frame, (960, round(h * 960 / w)))
        boxes = []
        with objc.autorelease_pool():
            raw = cv2.imencode(".jpg", small)[1].tobytes()
            data = NSData.dataWithBytes_length_(raw, len(raw))
            handler = self.V.VNImageRequestHandler.alloc().initWithData_options_(data, None)
            handler.performRequests_error_([self.request], None)
            for obs in self.request.results() or []:
                if obs.confidence() < 0.5:
                    continue
                r = obs.boundingBox()        # normalised, origin bottom-left
                boxes.append((r.origin.x * w, (1 - r.origin.y - r.size.height) * h,
                              r.size.width * w, r.size.height * h))
        return boxes

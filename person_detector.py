"""People detector built on Apple's Vision framework: finds whole people from any side, no model download."""
import cv2
import objc
import Vision
from Foundation import NSData

DETECT_WIDTH = 960


class PersonDetector:
    def __init__(self):
        self.request = Vision.VNDetectHumanRectanglesRequest.alloc().init()
        self.request.setUpperBodyOnly_(False)

    def __call__(self, frame):
        """Returns [(x, y, w, h), ...] in pixels of `frame`, origin top-left."""
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (DETECT_WIDTH, round(h * DETECT_WIDTH / w)))
        with objc.autorelease_pool():
            ok, jpg = cv2.imencode(".jpg", small)
            raw = jpg.tobytes()
            data = NSData.dataWithBytes_length_(raw, len(raw))
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
            handler.performRequests_error_([self.request], None)
            boxes = []
            for obs in self.request.results() or []:
                if obs.confidence() < 0.5:
                    continue
                r = obs.boundingBox()   # normalised, origin bottom-left
                boxes.append((r.origin.x * w, (1 - r.origin.y - r.size.height) * h,
                              r.size.width * w, r.size.height * h))
        return boxes

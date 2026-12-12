"""Holds camera 2 (Sony virtual camera) open for 15 s and saves the last frame to cam_2.jpg. Moves nothing."""
import time
import cv2

cap = cv2.VideoCapture(2)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
frame, n, end = None, 0, time.monotonic() + 15
while time.monotonic() < end:
    ok, f = cap.read()
    if ok:
        frame, n = f, n + 1
    time.sleep(0.03)
cap.release()
if frame is not None:
    cv2.imwrite("cam_2.jpg", frame)
    print(f"frames {n}, size {frame.shape[1]}x{frame.shape[0]}, mean brightness {frame.mean():.1f}")
print("done")

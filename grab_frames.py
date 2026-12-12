"""Saves one frame from every camera index to cam_N.jpg and prints the sizes. Moves nothing."""
import time
import cv2

for i in range(6):
    cap = cv2.VideoCapture(i)
    if not cap.isOpened():
        cap.release()
        continue
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    frame = None
    for _ in range(120):         # about 6 s, Continuity Camera needs time to wake
        ok, f = cap.read()
        if ok:
            frame = f
        time.sleep(0.05)
    if frame is None:
        print(f"camera {i}: opened, no frame", flush=True)
    else:
        cv2.imwrite(f"cam_{i}.jpg", frame)
        print(f"camera {i}: {frame.shape[1]}x{frame.shape[0]} -> cam_{i}.jpg", flush=True)
    cap.release()
print("done", flush=True)

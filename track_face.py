"""Face tracking: camera picture -> edelkrone head follows the face.

Camera sits on the head, so this is a closed loop: the face offset from the
frame centre becomes a joystick speed that turns the head towards the face.

Safe by default:
  * tracking starts DISARMED (head does not move); press T to arm / disarm
  * --dry-run never connects to the head, it only shows what it would send
  * face lost for > --lost-timeout seconds -> head and slider stop
  * slider follows the face size, inside --slide-toward / --slide-away cm of where the run started
  * Q / Esc / Ctrl+C -> device.move.stop() in a finally block

Keys in the preview window:  T arm/disarm   Space stop now   Q or Esc quit

Moves the head when armed. Run only after the owner has confirmed the motion.
"""
from __future__ import annotations

import argparse
import threading
import time

import cv2

SEND_PERIOD = 0.1  # joystick commands must be repeated about every 100 ms


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--camera", type=int, default=0, help="camera index (see --list)")
    p.add_argument("--list", action="store_true", help="list camera indexes and exit")
    p.add_argument("--mac", default=None, help="head MAC address (default: the only unit in range)")
    p.add_argument("--dry-run", action="store_true", help="do not connect to the head")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--max-speed", type=float, default=0.15, help="joystick cap, 0..1 of max speed")
    p.add_argument("--min-speed", type=float, default=0.0, help="lowest speed that makes the head start (raise step by step)")
    p.add_argument("--kp", type=float, default=0.35, help="proportional gain")
    p.add_argument("--kd", type=float, default=0.05, help="derivative gain (damping)")
    p.add_argument("--deadzone", type=float, default=0.08, help="ignore offsets smaller than this (0..1 of half frame)")
    p.add_argument("--lost-timeout", type=float, default=0.5)
    p.add_argument("--invert-pan", action="store_true", help="flip pan direction")
    p.add_argument("--invert-tilt", action="store_true", help="flip tilt direction")
    p.add_argument("--pan-range", type=float, default=45.0, help="disarm if pan moves this many degrees from where it was armed")
    p.add_argument("--tilt-range", type=float, default=20.0, help="same for tilt")
    p.add_argument("--no-slide", action="store_true", help="do not drive the slider")
    p.add_argument("--slide-toward", type=float, default=5.0, help="cm the slider may travel towards the person (slide_cm decreases)")
    p.add_argument("--slide-away", type=float, default=5.0, help="cm the slider may travel away (slide_cm increases)")
    p.add_argument("--slide-min", type=float, default=None, help="absolute lower slider limit in cm (overrides --slide-toward)")
    p.add_argument("--slide-max", type=float, default=None, help="absolute upper slider limit in cm (overrides --slide-away)")
    p.add_argument("--slide-speed", type=float, default=0.15, help="slider joystick cap, 0..1")
    p.add_argument("--slide-min-speed", type=float, default=0.08, help="lowest slider speed sent when it has to move")
    p.add_argument("--slide-deadzone", type=float, default=0.12, help="ignore face size changes smaller than this fraction")
    p.add_argument("--search-time", type=float, default=1.5, help="seconds to keep turning after the face is lost")
    p.add_argument("--search-speed", type=float, default=0.2)
    p.add_argument("--target", choices=("face", "person"), default="face", help="person: whole body, any side (Apple Vision)")
    p.add_argument("--aim", type=float, default=0.22, help="person mode: aim point, fraction of body height from the top")
    p.add_argument("--sweep-time", type=float, default=60.0, help="look left and right for this long after losing the target, then wait still")
    p.add_argument("--sweep-speed", type=float, default=0.2)
    p.add_argument("--no-tilt", action="store_true", help="pan only, even if the head has tilt")
    return p.parse_args()


def list_cameras():
    for i in range(6):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            ok, frame = cap.read()
            print(f"camera {i}: {'%dx%d' % (frame.shape[1], frame.shape[0]) if ok else 'opened, no frame'}")
        cap.release()


def shape_speed(err, prev_err, dt, a):
    """P+D controller with deadzone, cap and a minimum starting speed."""
    if abs(err) < a.deadzone:
        return 0.0
    d = (err - prev_err) / dt if dt > 0 else 0.0
    u = a.kp * err + a.kd * d
    sign = 1.0 if u >= 0 else -1.0
    mag = min(abs(u), a.max_speed)
    if 0 < mag < a.min_speed:
        mag = a.min_speed
    return sign * min(mag, a.max_speed)


class HeadLink:
    """Sends the latest command every 100 ms from its own thread."""

    def __init__(self, device, has_tilt, pan_range, tilt_range):
        self.device, self.has_tilt = device, has_tilt
        self.pan_range, self.tilt_range = pan_range, tilt_range
        self.origin = None          # (pan_deg, tilt_deg) at the moment of arming
        self.stamp = 0.0            # when the camera loop last gave a command
        self.slide = 0.0
        self.search = self.sweep_dir = 0
        self.sweep_speed, self.sweep_prev, self.flipped = 0.2, 0.0, 0.0
        self.tilt_sign, self.tilt_prev = -1, 0.0
        self.has_slide = False
        self.slide_origin = None    # set once per run, re-arming does not move the limits
        self.slide_toward = self.slide_away = 0.0
        self.pan = self.tilt = 0.0
        self.armed = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def set(self, pan, tilt, slide=0.0, search=0):
        with self._lock:
            self.pan, self.tilt, self.slide, self.search = pan, tilt, slide, search
            self.stamp = time.monotonic()

    def _limit_slide(self, slide):
        """Positive speed raises slide_cm. Slows near a limit, stops at it; never disarms."""
        pos = self.device.status.pose.slide_cm
        if pos is None or not slide:
            return 0.0, None
        delta = pos - self.slide_origin
        room = self.slide_toward + delta if slide < 0 else self.slide_away - delta
        if room <= 0:
            return 0.0, None
        return slide * min(1.0, max(0.3, room / 6.0)), None

    def _sweep(self, first_dir):
        """Looking for a lost target: pan back and forth inside the range, tilt back to where it was armed."""
        pose = self.device.status.pose
        if pose.pan_deg is None or self.origin is None:
            return 0.0, 0.0, None
        if not self.sweep_dir:
            self.sweep_dir, self.sweep_prev, self.tilt_sign, self.tilt_prev = first_dir, 1e9, -1, 1e9
        off = abs((pose.pan_deg - self.origin[0] + 180.0) % 360.0 - 180.0)
        if off >= 0.9 * self.pan_range and off > self.sweep_prev + 0.3 and time.monotonic() - self.flipped > 1.5:
            self.sweep_dir, self.flipped = -self.sweep_dir, time.monotonic()
        self.sweep_prev = off
        tilt = 0.0
        if self.has_tilt and pose.tilt_deg is not None and self.origin[1] is not None:
            d = pose.tilt_deg - self.origin[1]
            if abs(d) > 4.0:
                if abs(d) > self.tilt_prev + 2.0:      # going the wrong way: flip
                    self.tilt_sign = -self.tilt_sign
                    self.tilt_prev = abs(d)
                self.tilt_prev = min(self.tilt_prev, abs(d))
                tilt = self.tilt_sign * (0.12 if d > 0 else -0.12)
        return self.sweep_dir * self.sweep_speed, tilt, None

    def _limit_head(self, pan, tilt):
        """Holds the head at the edge of its range. Returns (pan, tilt, reason to disarm)."""
        pose = self.device.status.pose
        if pose.pan_deg is None:
            return 0.0, 0.0, "pan position unknown"
        if self.origin is None:
            self.origin = (pose.pan_deg, pose.tilt_deg)
        out = [pan, tilt]
        for i, (pos, limit) in enumerate(((pose.pan_deg, self.pan_range), (pose.tilt_deg, self.tilt_range))):
            if pos is None or self.origin[i] is None:
                continue
            delta = (pos - self.origin[i] + 180.0) % 360.0 - 180.0
            if abs(delta) > limit + 30.0:      # backstop if the direction assumption were wrong
                return 0.0, 0.0, f"{('pan', 'tilt')[i]} went {delta:+.0f} deg from start"
            if abs(delta) >= limit and out[i] * delta > 0:
                out[i] = 0.0                   # no further out; moving back is allowed
        return out[0], out[1], None

    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                pan, tilt, slide, armed = self.pan, self.tilt, self.slide, self.armed
                search = self.search
                if time.monotonic() - self.stamp > 0.5:   # camera loop stalled
                    pan = tilt = slide = 0.0
                    search = 0
            if not armed:
                self.origin = None
            if self.device is not None and armed:
                try:
                    if search:
                        pan, tilt, why = self._sweep(search)
                        slide = 0.0
                    else:
                        self.sweep_dir = 0
                        pan, tilt, why = self._limit_head(pan, tilt)
                    axes = {"pan": pan}
                    if self.has_tilt:
                        axes["tilt"] = tilt
                    if self.has_slide and not why:
                        axes["slide"], why = self._limit_slide(slide)
                    if why:
                        self.armed = False
                        self.halt()
                        print("DISARMED:", why, flush=True)
                        continue
                    self.device.move.joystick(**axes)
                except Exception as e:  # keep the loop alive, report once
                    print("send error:", e)
                    self.armed = False
            time.sleep(SEND_PERIOD)

    def halt(self):
        self.set(0.0, 0.0)
        if self.device is not None:
            try:
                self.device.move.stop()
            except Exception as e:
                print("stop error:", e)

    def close(self):
        self._stop.set()
        self._t.join(timeout=1.0)


def main():
    a = parse_args()
    if a.list:
        list_cameras()
        return

    cap = cv2.VideoCapture(a.camera)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, a.height)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # less latency
    if not cap.isOpened():
        raise SystemExit("Camera did not open. Try --list, and allow Camera for Terminal.")

    device, has_tilt, has_slide = None, False, False
    if not a.dry_run:
        import edelkrone

        device = edelkrone.connect(mac=a.mac)
        axes = {ax.name.lower() for ax in device.info.axes}
        has_tilt = "tilt" in axes and not a.no_tilt
        has_slide = "slide" in axes and not a.no_slide
        device.poll_position()
        time.sleep(1.0)
        device.refresh()
        print(f"connected {device.info.name}, axes: {sorted(axes)}; tilt tracking: {has_tilt}; slider: {has_slide}")

    link = HeadLink(device, has_tilt, a.pan_range, a.tilt_range)
    link.sweep_speed = a.sweep_speed
    if has_slide:
        link.slide_origin = device.status.pose.slide_cm
        if link.slide_origin is None:
            print("slider position unknown: slider disabled")
        else:
            start = link.slide_origin
            toward = a.slide_toward if a.slide_min is None else max(0.0, start - a.slide_min)
            away = a.slide_away if a.slide_max is None else max(0.0, a.slide_max - start)
            link.has_slide, link.slide_toward, link.slide_away = True, toward, away
            print(f"slider start {start:.1f} cm, allowed {start - toward:.1f} .. {start + away:.1f} cm")
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    people = None
    if a.target == "person":
        from person_detector import PersonDetector
        people = PersonDetector()
    report_t, frames = time.time(), 0
    prev_ex = prev_ey = 0.0
    prev_t = time.time()
    last_seen = 0.0
    box = None
    ref_w = size = None
    last_pan = last_tilt = 0.0     # face width at arming, smoothed face width now
    moving = False
    prev_small = None
    changed_at = time.time()
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("no frame from camera")
                break
            now = time.time()
            dt = now - prev_t
            prev_t = now
            h, w = frame.shape[:2]

            # detect on a small grayscale copy for speed
            scale = 480.0 / w
            small = cv2.cvtColor(cv2.resize(frame, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
            if prev_small is None or prev_small.shape != small.shape or (small != prev_small).any():
                changed_at = now
            prev_small = small
            if people is not None:
                faces = [tuple(v * scale for v in r) for r in people(frame)]
            else:
                faces = cascade.detectMultiScale(small, 1.1, 5, minSize=(40, 40))
                if not len(faces):
                    faces = profile.detectMultiScale(small, 1.1, 7, minSize=(40, 40))
                    if not len(faces):      # the other profile: search the mirrored picture
                        faces = [(small.shape[1] - x - fw, y, fw, fh) for x, y, fw, fh in
                                 profile.detectMultiScale(cv2.flip(small, 1), 1.1, 7, minSize=(40, 40))]
            if len(faces):
                # largest face; if we had one, prefer the one nearest to it
                if box is not None:
                    bx, by = box[0] + box[2] / 2, box[1] + box[3] / 2
                    f = min(faces, key=lambda r: (r[0] / scale + r[2] / scale / 2 - bx) ** 2 + (r[1] / scale + r[3] / scale / 2 - by) ** 2)
                else:
                    f = max(faces, key=lambda r: r[2] * r[3])
                box = tuple(int(v / scale) for v in f)
                last_seen = now

            pan_cmd = tilt_cmd = 0.0
            search = 0
            seen = box is not None and (now - last_seen) < a.lost_timeout and (now - changed_at) < 0.5
            if seen:
                cx, cy = box[0] + box[2] / 2, box[1] + box[3] * (a.aim if people else 0.5)
                ex = (cx - w / 2) / (w / 2)   # +: face is right of centre
                ey = (cy - h / 2) / (h / 2)   # +: face is below centre
                pan_cmd = shape_speed(ex, prev_ex, dt, a) * (-1 if a.invert_pan else 1)
                if has_tilt or a.dry_run:
                    tilt_cmd = -shape_speed(ey, prev_ey, dt, a) * (-1 if a.invert_tilt else 1)
                prev_ex, prev_ey = ex, ey
                last_pan, last_tilt = pan_cmd, tilt_cmd
            else:
                if not link.armed:
                    last_pan = last_tilt = 0.0
                elif now - last_seen < a.lost_timeout + a.search_time and now - changed_at < 0.5:
                    pan_cmd = a.search_speed * ((last_pan > 0) - (last_pan < 0))
                    tilt_cmd = a.search_speed * ((last_tilt > 0) - (last_tilt < 0))
                elif 0 < last_seen and now - last_seen < a.sweep_time and now - changed_at < 0.5:
                    search = -1 if last_pan < 0 else 1
                box = None
                prev_ex = prev_ey = 0.0

            slide_cmd, err = 0.0, 0.0
            if seen:
                dim = box[3] if people else box[2]   # body height does not change when turning round
                size = dim if size is None else 0.6 * size + 0.4 * dim
                if link.armed and ref_w is None:
                    ref_w = size
                if ref_w:
                    err = (ref_w - size) / ref_w          # + : face got smaller, person moved away
                    # hysteresis: start outside the deadzone, stop once well inside it
                    moving = abs(err) > (a.slide_deadzone / 2 if moving else a.slide_deadzone)
                    if people and box[1] + box[3] > 0.97 * h and err > 0:
                        moving = False                    # body cut off by the frame: height is not a distance
                    if moving:
                        mag = max(a.slide_min_speed, min(a.slide_speed, abs(err) * 1.0))
                        slide_cmd = -mag if err > 0 else mag   # towards the person = negative
            else:
                size, moving = None, False
            if not link.armed:
                ref_w, moving = None, False

            link.set(pan_cmd, tilt_cmd if has_tilt else 0.0, slide_cmd, search)
            frames += 1
            if now - report_t > 3.0:
                seen_txt = f"box {box[2]}x{box[3]} of {w}x{h}" if seen else ("nobody, searching" if search else "nobody")
                print(f"{a.target}: {seen_txt}, {frames / (now - report_t):.0f} fps, {'ARMED' if link.armed else 'disarmed'}", flush=True)
                report_t, frames = now, 0

            # overlay
            cv2.drawMarker(frame, (w // 2, h // 2), (255, 255, 255), cv2.MARKER_CROSS, 30, 1)
            if box:
                x, y, bw, bh = box
                cv2.rectangle(frame, (x, y), (x + bw, y + bh), (0, 255, 0) if link.armed else (0, 200, 255), 2)
            state = "ARMED" if link.armed else "disarmed"
            mode = " DRY-RUN" if a.dry_run else ""
            cv2.putText(frame, f"{state}{mode}  pan {pan_cmd:+.2f}  tilt {tilt_cmd:+.2f}  slide {slide_cmd:+.2f}  size {err:+.2f}",
                        (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0) if link.armed else (0, 200, 255), 2)
            cv2.imshow("edelkrone face tracking  [T arm, Space stop, Q quit]", frame)

            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            if k == ord("t"):
                link.armed = not link.armed
                if not link.armed:
                    link.halt()
                print("ARMED" if link.armed else "disarmed")
            if k == ord(" "):
                link.armed = False
                link.halt()
                print("stopped, disarmed")
    except KeyboardInterrupt:
        pass
    finally:
        link.armed = False
        link.halt()
        link.close()
        if device is not None:
            device.disconnect()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

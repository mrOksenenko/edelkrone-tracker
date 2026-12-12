#!/bin/zsh
cd "$(dirname "$0")"
# MOVES HeadPLUS and slider when armed (press T). Space = stop, Q = quit. Starts disarmed.
# Camera 0 must be the iPhone: with the Mac's own camera the rig would chase a picture that does not move with it.
if ! system_profiler SPCameraDataType | grep -q "iPhone"; then
  echo "iPhone camera not found. Nothing started." | tee track_head.txt
else
  ~/edelkrone-env/bin/python -u track_face.py --camera 0 --mac 4C:11:AE:7A:68:94 --max-speed 1.0 --kp 1.5 --kd 0.15 --lost-timeout 0.2 --pan-range 75 --tilt-range 30 --target person --search-time 2.5 --deadzone 0.06 --slide-speed 0.3 --slide-deadzone 0.09 --slide-min -27 --slide-max 25 2>&1 | tee track_head.txt
fi
echo; echo "Press Enter to close."; read

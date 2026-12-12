#!/bin/zsh
cd "$(dirname "$0")"
# Preview + face detection only. Does NOT connect to the head and does NOT move anything.
# Camera 0 = iPhone when it is connected. Indexes change; check with: track_face.py --list
~/edelkrone-env/bin/python -u track_face.py --dry-run --camera 0 2>&1 | tee track_dry.txt
echo
echo "Press Enter to close."
read

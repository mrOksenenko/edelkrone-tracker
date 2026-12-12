#!/bin/zsh
cd "$(dirname "$0")"
# Saves one frame per camera. Moves nothing. Output saved to grab_frames.txt
~/edelkrone-env/bin/python -u grab_frames.py 2>&1 | tee grab_frames.txt
echo; echo "Press Enter to close."; read

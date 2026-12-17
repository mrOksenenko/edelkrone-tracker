#!/bin/zsh
cd "$(dirname "$0")"
# Asks for text, distance and size, then MOVES the HeadPLUS and lights its laser.
~/edelkrone-env/bin/python -u laser_draw.py ask 2>&1 | tee -i laser_draw.log
echo; echo "Press Enter to close."; read

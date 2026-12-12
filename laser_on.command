#!/bin/zsh
cd "$(dirname "$0")"
# Turns the range laser on for 10 s (internal SDK command), then switches it off. Output saved to laser_on.txt
~/edelkrone-env/bin/python -u laser_on.py 2>&1 | tee laser_on.txt
echo; echo "Press Enter to close."; read

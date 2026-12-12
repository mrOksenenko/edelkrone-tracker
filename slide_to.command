#!/bin/zsh
cd "$(dirname "$0")"
# MOVES the slider to the middle of the rail (0 cm). Output saved to slide_to.txt
~/edelkrone-env/bin/python -u slide_to.py 0 2>&1 | tee slide_to.txt
echo; echo "Press Enter to close."; read

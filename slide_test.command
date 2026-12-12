#!/bin/zsh
cd "$(dirname "$0")"
# MOVES the slider 3 cm and back. Output saved to slide_test.txt
~/edelkrone-env/bin/python -u slide_test.py 2>&1 | tee slide_test.txt
echo; echo "Press Enter to close."; read

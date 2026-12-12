#!/bin/zsh
cd "$(dirname "$0")"
# MOVES the focus motor (lens sweep first, then 20 percentage points). Output saved to focus_move.txt
~/edelkrone-env/bin/python focus_move.py 2>&1 | tee focus_move.txt
echo; echo "Press Enter to close."; read

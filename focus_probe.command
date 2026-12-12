#!/bin/zsh
cd "$(dirname "$0")"
# Read-only. Moves nothing. Output saved to focus_probe.txt
~/edelkrone-env/bin/python focus_probe.py 2>&1 | tee focus_probe.txt
echo; echo "Press Enter to close."; read

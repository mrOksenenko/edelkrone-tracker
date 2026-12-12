#!/bin/zsh
cd "$(dirname "$0")"
# Read-only. Sends no command. Output saved to laser_probe.txt
~/edelkrone-env/bin/python -u laser_probe.py 2>&1 | tee laser_probe.txt
echo; echo "Press Enter to close."; read

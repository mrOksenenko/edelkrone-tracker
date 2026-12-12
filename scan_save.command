#!/bin/zsh
cd "$(dirname "$0")"
# Read-only scan of units in Bluetooth range. Moves nothing. Output is saved to scan_result.txt.
~/edelkrone-env/bin/python scan_units.py 2>&1 | tee scan_result.txt
echo
echo "Press Enter to close."
read

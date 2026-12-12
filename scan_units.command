#!/bin/zsh
cd "$(dirname "$0")"
~/edelkrone-env/bin/python scan_units.py
echo
echo "Press Enter to close."
read

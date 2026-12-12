#!/bin/zsh
cd "$(dirname "$0")"
# Laser on, measures distance, learns it into target slot P1 (overwrites it), then aborts. Output saved to laser_measure.txt
~/edelkrone-env/bin/python -u laser_measure.py 2>&1 | tee laser_measure.txt
echo; echo "Press Enter to close."; read

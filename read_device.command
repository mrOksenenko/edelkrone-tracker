#!/bin/zsh
cd "$(dirname "$0")"
# Read-only: connects, prints identity and status. Moves nothing. Output is also saved to last_run.txt.
~/edelkrone-env/bin/python -m edelkrone.examples.read_device 2>&1 | tee last_run.txt
echo
echo "Press Enter to close."
read

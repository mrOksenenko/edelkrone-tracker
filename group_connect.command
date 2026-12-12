#!/bin/zsh
cd "$(dirname "$0")"
# Joins head + motor module. Sends no movement. Output saved to group_connect.txt
~/edelkrone-env/bin/python -u group_connect.py 2>&1 | tee group_connect.txt
echo; echo "Press Enter to close."; read

#!/bin/zsh
cd "$(dirname "$0")"
~/edelkrone-env/bin/python -u grab_sony.py 2>&1 | tee grab_sony.txt
echo; echo "Press Enter to close."; read

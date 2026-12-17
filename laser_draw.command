#!/bin/zsh
cd "$(dirname "$0")"
# MOVES the HeadPLUS and lights its laser. Arguments come from laser_draw_args.txt (default: check).
args=(check)
[[ -f laser_draw_args.txt ]] && args=(${(Q)${(z)"$(<laser_draw_args.txt)"}})
~/edelkrone-env/bin/python -u laser_draw.py "${args[@]}" 2>&1 | tee -i laser_draw.log
echo; echo "Press Enter to close."; read

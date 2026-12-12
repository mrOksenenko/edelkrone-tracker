#!/bin/zsh
# Builds dist/edelkrone Tracker.app
cd "$(dirname "$0")" && ~/edelkrone-env/bin/python -B tests/test_engine.py && ~/edelkrone-env/bin/pyinstaller --noconfirm --clean tracker.spec

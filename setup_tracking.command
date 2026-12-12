#!/bin/zsh
# Installs the packages the face tracker needs into the existing edelkrone venv. Moves nothing.
~/edelkrone-env/bin/pip install "opencv-python<5" numpy
echo
echo "Done. Press Enter to close."
read

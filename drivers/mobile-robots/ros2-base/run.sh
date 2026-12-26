#!/usr/bin/env bash
# Starts driver.py with the Python of ROS 2. The runtime names its own Python, which knows where the YantraStack SDK is.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
YANTRA_SDK=$("${YANTRA_PYTHON:-python3}" -c 'import os, yantrastack; print(os.path.dirname(os.path.dirname(os.path.abspath(yantrastack.__file__))))')
export YANTRA_SDK PYTHONDONTWRITEBYTECODE=1
native=/opt/ros/${YANTRA_ROS_DISTRO:-jazzy}/setup.bash
if [ -f "$native" ]; then
  set +u
  # shellcheck source=/dev/null
  . "$native"
  set -u
  exec python3 -u "$here/driver.py"
fi
project=$here/../../../scripts/ros2.sh # a copy of the project with its own ROS 2
if [ -x "$project" ]; then exec "$project" run python -u "$here/driver.py"; fi
echo "ROS 2 is not installed on this computer: there is no $native" >&2
exit 1

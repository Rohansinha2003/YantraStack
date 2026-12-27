#!/usr/bin/env bash
# Starts driver.py with the Python that has Unitree's library. setup.sh prepares it.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
YANTRA_SDK=$("${YANTRA_PYTHON:-python3}" -c 'import os, yantrastack; print(os.path.dirname(os.path.dirname(os.path.abspath(yantrastack.__file__))))')
export YANTRA_SDK PYTHONDONTWRITEBYTECODE=1
for folder in "$here/../../../.tools/unitree-venv" /opt/yantrastack-unitree; do
  if [ -x "$folder/bin/python" ]; then exec "$folder/bin/python" -u "$here/driver.py"; fi
done
echo "Unitree's library is not installed. Run $here/setup.sh first." >&2
exit 1

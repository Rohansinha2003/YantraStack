#!/usr/bin/env bash
# Installs Unitree's Python library in a folder of its own: .tools/unitree-venv in a copy of the project, or
# /opt/yantrastack-unitree on a computer with an installed YantraStack. It downloads from PyPI and GitHub.
#   drivers/humanoids/unitree/setup.sh [FOLDER]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
revision=814556d15970dd2ecf1c9984e845ca02ab07e206 # of 2026-09-21, the one this driver was written with
if [ $# -gt 0 ]; then folder=$1; elif [ -f "$here/../../../pyproject.toml" ]; then folder=$here/../../../.tools/unitree-venv; else folder=/opt/yantrastack-unitree; fi
command -v uv >/dev/null || { echo "This needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
# The library asks for exactly this version of Cyclone DDS. On x86_64 Linux and on a Mac it comes ready for Python 3.10;
# elsewhere pip builds it and needs the C library first, as the maker's README describes.
uv venv --quiet --allow-existing --python 3.10 "$folder"
uv pip install --quiet --python "$folder/bin/python" "cyclonedds==0.10.2" "numpy>=1.26,<3"
uv pip install --quiet --python "$folder/bin/python" --no-deps "unitree_sdk2py @ git+https://github.com/unitreerobotics/unitree_sdk2_python@$revision"
"$folder/bin/python" -c "import unitree_sdk2py.core.channel; print('Unitree library ready')"

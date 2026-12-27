#!/usr/bin/env bash
# Installs Unitree's Python library in a folder of its own: .tools/unitree-venv in a copy of the project, or
# /opt/yantrastack-unitree on a computer with an installed YantraStack. It downloads from PyPI and GitHub.
#   drivers/humanoids/unitree/setup.sh [FOLDER]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
revision=814556d15970dd2ecf1c9984e845ca02ab07e206 # of 2026-09-21, the one this driver was written with
if [ $# -gt 0 ]; then folder=$1; elif [ -f "$here/../../../pyproject.toml" ]; then folder=$here/../../../.tools/unitree-venv; else folder=/opt/yantrastack-unitree; fi
command -v uv >/dev/null || { echo "This needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
uv venv --quiet --allow-existing --python 3.10 "$folder"
# The library asks for exactly this version of Cyclone DDS. On x86_64 Linux and on a Mac it comes ready for Python 3.10.
# On Linux with an ARM processor, for example on the computer inside a robot, its C library has to be built first.
if [ "$(uname -s)-$(uname -m)" = Linux-aarch64 ]; then
  export CYCLONEDDS_HOME=$folder/cyclonedds
  if [ ! -e "$CYCLONEDDS_HOME/lib/libddsc.so" ]; then
    for tool in git cmake cc; do command -v "$tool" >/dev/null || { echo "This needs git, cmake and a compiler: sudo apt install git cmake g++" >&2; exit 1; }; done
    work=$(mktemp -d)
    trap 'rm -rf "${work:?}"' EXIT
    git clone --quiet --depth 1 --branch 0.10.2 https://github.com/eclipse-cyclonedds/cyclonedds "$work/source" 2>/dev/null
    [ "$(git -C "$work/source" rev-parse HEAD)" = 9995905bce6c4cf9f740d6438bbf7fcfd1c83dfd ] || { echo "Cyclone DDS 0.10.2 is not what it was when this driver was written." >&2; exit 1; }
    echo "Building Cyclone DDS"
    # This version passes snprintf a size that is too large when it writes down its settings. The text always fits, but the
    # strictest check of newer compilers, the default on Ubuntu 24.04, ends the program there. One level less does not.
    build() {
      cmake -S "$work/source" -B "$work/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$CYCLONEDDS_HOME" -DCMAKE_INSTALL_LIBDIR=lib \
        -DCMAKE_C_FLAGS="-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=2" -DENABLE_SSL=OFF -DENABLE_SECURITY=OFF -DENABLE_SHM=OFF &&
        cmake --build "$work/build" --parallel --target install
    }
    if ! build >"$work/log" 2>&1; then tail -20 "$work/log" >&2; exit 1; fi
  fi
fi
uv pip install --quiet --python "$folder/bin/python" "cyclonedds==0.10.2" "numpy>=1.26,<3"
uv pip install --quiet --python "$folder/bin/python" --no-deps "unitree_sdk2py @ git+https://github.com/unitreerobotics/unitree_sdk2_python@$revision"
"$folder/bin/python" -c "import unitree_sdk2py.core.channel; print('Unitree library ready')"

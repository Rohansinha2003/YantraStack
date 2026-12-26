#!/usr/bin/env bash
# Installs PlatformIO inside the project. Compilers are downloaded into .tools on the first build.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .tools/pio-venv/bin/pio ] && { .tools/pio-venv/bin/pio --version; exit 0; }
if command -v uv >/dev/null; then
  uv venv --python 3.13 .tools/pio-venv
  uv pip install --python .tools/pio-venv/bin/python 'platformio>=6.1' pip
else
  python3 -m venv .tools/pio-venv
  .tools/pio-venv/bin/pip install 'platformio>=6.1'
fi
.tools/pio-venv/bin/pio --version

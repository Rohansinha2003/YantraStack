#!/usr/bin/env bash
# Builds the native parts. Usage: scripts/build.sh [debug|release] [target...]
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.venv/bin:$PATH"
kind="${1:-release}"
shift || true
options=(-DCMAKE_BUILD_TYPE=RelWithDebInfo)
[ "$kind" = debug ] && options=(-DCMAKE_BUILD_TYPE=Debug -DYANTRA_SANITIZE=ON)
cmake -S . -B "build/$kind" -G Ninja "${options[@]}" >/dev/null
# A compiler takes up to 0.9 GB. A Raspberry Pi has a core for each, but not the memory.
jobs="$(getconf _NPROCESSORS_ONLN)"
if [ -r /proc/meminfo ]; then
  fit="$(awk '/MemAvailable/ {print int($2 / 900000)}' /proc/meminfo)"
  [ "$fit" -lt "$jobs" ] && jobs=$((fit > 0 ? fit : 1))
fi
log="$(mktemp)"
if ! ninja -C "build/$kind" -j "$jobs" "$@" >"$log" 2>&1; then
  grep -E '(error|warning|note: in instantiation|undefined|ld:)' "$log" | cut -c1-240 | head -30
  rm -f "$log"
  exit 1
fi
rm -f "$log"

#!/usr/bin/env bash
# Compiles Yantra Micro and records how much memory it uses. Usage: scripts/firmware.sh [uno nano mega esp32 stm32]
# Nothing is uploaded. Uploading is a separate, explicit step: yantra firmware upload
set -euo pipefail
cd "$(dirname "$0")/.."
pio=.tools/pio-venv/bin/pio
[ -x "$pio" ] || pio="$(command -v pio)" || { echo "PlatformIO is missing. Run: make firmware-tools" >&2; exit 1; }
export PLATFORMIO_CORE_DIR="${PLATFORMIO_CORE_DIR:-$PWD/.tools/platformio}"
boards=("$@")
[ ${#boards[@]} -eq 0 ] && boards=(uno nano mega esp32 stm32)
mkdir -p build/firmware-logs  # PlatformIO empties its own folder when the configuration changes
for board in "${boards[@]}"; do
  log="build/firmware-logs/$board.log"
  if ! "$pio" run -d firmware -e "$board" >"$log" 2>&1; then
    grep -E '(error|Error)' "$log" | head -20 >&2
    exit 1
  fi
  printf '%-6s %s | %s\n' "$board" "$(grep -E '^RAM' "$log" | tail -1 | sed 's/ \{2,\}/ /g')" "$(grep -E '^Flash' "$log" | tail -1 | sed 's/ \{2,\}/ /g')"
  grep -c 'warning:' "$log" | sed "s/^/       warnings: /" | grep -v ': 0$' || true
done

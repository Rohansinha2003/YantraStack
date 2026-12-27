#!/usr/bin/env bash
# Compiles yantrad and the virtual board for 64-bit PCs on an ARM computer with Ubuntu 24.04, and runs the tests of the
# core with the result if this computer can run programs for PCs (through Rosetta or QEMU).
#
#   scripts/cross.sh OUTPUT-FOLDER
set -euo pipefail
cd "$(dirname "$0")/.."
output="${1:?Give an output folder}"
[ "$(uname -sm)" = "Linux aarch64" ] || { echo "This is for Linux on ARM. On a PC use: scripts/build.sh release" >&2; exit 1; }
packages=(g++-x86-64-linux-gnu libsqlite3-dev:amd64 libstdc++6:amd64)
if ! dpkg -s "${packages[@]}" >/dev/null 2>&1; then
  sources=/etc/apt/sources.list.d
  grep -q '^Architectures:' $sources/ubuntu.sources || sudo sed -i 's/^Types: deb$/Types: deb\nArchitectures: arm64/' $sources/ubuntu.sources
  sudo dpkg --add-architecture amd64
  printf 'Types: deb\nArchitectures: amd64\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: noble noble-updates noble-security\nComponents: main universe\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' |
    sudo tee $sources/pc.sources >/dev/null
  sudo apt-get update -q >/dev/null
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends "${packages[@]}" >/dev/null
fi
build=build/release-x86_64
scripts/build.sh release-x86_64
if $build/yantrad --version; then
  ctest --test-dir $build --output-on-failure
else
  echo "This computer cannot run programs for PCs, so the result was not tested."
fi
mkdir -p "$output"
cp $build/yantrad $build/firmware/host/yantra-micro-host "$output/"
x86_64-linux-gnu-strip "$output"/yantra*

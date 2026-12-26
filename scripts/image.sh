#!/usr/bin/env bash
# Builds a system image in dist/, on Linux or, through the machine of scripts/vm.sh, on a Mac.
#
#   scripts/image.sh rpi|amd64|arm64
#
# It uses the release that scripts/package.sh made for that processor, and builds one if there is none.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  rpi | arm64) kind=linux-arm64 ;;
  amd64) kind=linux-x86_64 ;;
  *) sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
version="$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)"
release="dist/yantrastack-$version-$kind.tar.gz"
[ -f "$release" ] || scripts/package.sh "$kind"
if [ "$(uname -s)" = Linux ]; then exec sudo os/images/build.sh "$1" "$release" dist; fi
mkdir -p .tools/vm/out/images
cp "$release" .tools/vm/out/images/
# Programs for PCs run through Rosetta, if macOS has it.
scripts/vm.sh run bash -c '[ -e /mnt/rosetta/rosetta ] || { sudo mkdir -p /mnt/rosetta && sudo mount -t virtiofs rosetta /mnt/rosetta; } 2>/dev/null
  [ -e /proc/sys/fs/binfmt_misc/rosetta ] || [ ! -e /mnt/rosetta/rosetta ] || printf %s ":rosetta:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x3e\x00:\xff\xff\xff\xff\xff\xfe\xfe\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/mnt/rosetta/rosetta:OCF" | sudo tee /proc/sys/fs/binfmt_misc/register >/dev/null
  sudo os/images/build.sh "$0" "/mnt/out/images/$1" /mnt/out/images' "$1" "$(basename "$release")"
mv .tools/vm/out/images/"yantrastack-$version-$1".* dist/
rm -f ".tools/vm/out/images/$(basename "$release")"

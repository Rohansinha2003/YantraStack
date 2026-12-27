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
PATH="$PWD/.venv/bin:$PATH"
if [ "$(uname -s)" = Linux ]; then
  sudo os/images/build.sh "$1" "$release" dist
  exec python3 scripts/release.py checksums
fi
mkdir -p .tools/vm/out/images
cp "$release" .tools/vm/out/images/
[ "$1" = amd64 ] && scripts/vm.sh rosetta
scripts/vm.sh run sudo os/images/build.sh "$1" "/mnt/out/images/$(basename "$release")" /mnt/out/images
mv .tools/vm/out/images/"yantrastack-$version-$1".* dist/
rm -f ".tools/vm/out/images/$(basename "$release")"
python3 scripts/release.py checksums

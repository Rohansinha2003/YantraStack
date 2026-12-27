#!/usr/bin/env bash
# Builds a release in dist/: an archive with everything in it, and the same as a signed update (.yup).
#
#   scripts/package.sh [TARGET]    linux-arm64, linux-x86_64 or macos-arm64; without it: this computer
#   scripts/package.sh --lock      choose the versions of the Python packages again (os/images/locks)
#
# The native programs are compiled on the target itself. On a Mac, those for Linux are compiled in the machine of
# scripts/vm.sh. The update is signed with the key named in YANTRA_RELEASE_KEY; create one once with
# "yantra package key release-NAME" and keep the file safe, because it can replace the software of every robot that
# trusts it. Building twice from the same commit gives the same archive.
set -euo pipefail
cd "$(dirname "$0")/.."
PATH="$PWD/.venv/bin:$PATH"
targets=(linux-arm64 linux-x86_64 macos-arm64)
declare_platform() {
  case "$1" in
    linux-arm64) platform=aarch64-manylinux_2_39 python=3.12 ;;
    linux-x86_64) platform=x86_64-manylinux_2_39 python=3.12 ;;
    macos-arm64) platform=aarch64-apple-darwin python=3.13 ;;
    *) echo "Unknown target: $1. There are: ${targets[*]}" >&2; exit 2 ;;
  esac
}

if [ "${1:-}" = --lock ]; then
  for target in linux-arm64 macos-arm64; do # the file for Linux holds the hashes for both processors
    declare_platform "$target"
    uv pip compile pyproject.toml --quiet --upgrade --only-binary :all: --generate-hashes --no-header --no-annotate \
      --extra api --extra sim --extra ai --extra claude --extra pi --extra postgres --extra tracing \
      --python-platform "$platform" --python-version "$python" -o "os/images/locks/${target%-*}.txt"
    echo "os/images/locks/${target%-*}.txt: $(grep -c '==' "os/images/locks/${target%-*}.txt") packages"
  done
  exit
fi

here="$(uname -s | sed 's/Darwin/macos/;s/Linux/linux/')-$(uname -m | sed 's/aarch64/arm64/')"
target="${1:-$here}"
declare_platform "$target"
programs="build/programs/$target"
mkdir -p "$programs" build/wheels dist

echo "1/4 Programs for $target"
if [ "$target" = "$here" ]; then
  scripts/build.sh release
  cp build/release/yantrad build/release/firmware/host/yantra-micro-host "$programs/"
  if [ "$(uname -s)" = Darwin ]; then
    strip -x "$programs"/yantra* 2>/dev/null
    codesign --force --sign - "$programs"/yantra* 2>/dev/null
  else
    strip "$programs"/yantra*
  fi
elif [ "$here-$target" = macos-arm64-linux-arm64 ]; then
  scripts/vm.sh run bash -c 'scripts/build.sh release && mkdir -p /mnt/out/programs && cp build/release/yantrad build/release/firmware/host/yantra-micro-host /mnt/out/programs/ && strip /mnt/out/programs/*'
  cp .tools/vm/out/programs/* "$programs/"
elif [ "$here-$target" = macos-arm64-linux-x86_64 ]; then
  scripts/vm.sh rosetta
  scripts/vm.sh run scripts/cross.sh /mnt/out/programs-x86_64
  cp .tools/vm/out/programs-x86_64/* "$programs/"
elif [ "$here-$target" = linux-arm64-linux-x86_64 ]; then
  scripts/cross.sh "$programs"
elif [ ! -x "$programs/yantrad" ]; then
  echo "Compile yantrad and yantra-micro-host on $target (scripts/build.sh release) and copy them to $programs." >&2
  exit 1
fi

echo "2/4 Studio"
[ -d node_modules ] || npm ci --no-audit --no-fund --silent
npm run build --silent --workspace sdk/typescript
npm run build --silent --workspace apps/studio >/dev/null

echo "3/4 Python packages"
python3 scripts/release.py wheels "$target" "$python"

echo "4/4 Archive"
python3 scripts/release.py archive "$target" "$python"

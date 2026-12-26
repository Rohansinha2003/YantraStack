#!/usr/bin/env bash
# Prepares Ubuntu or Debian for working on YantraStack. Run it once with sudo, then "make setup" without.
#
#   sudo scripts/linux-setup.sh            install the packages and allow the sandbox for this folder
#   sudo scripts/linux-setup.sh --check    only say what is missing
#
# It installs compilers and libraries with apt, and, where AppArmor asks for it, one profile that lets the runtime
# built in this folder use bubblewrap. Remove the profile with: sudo rm /etc/apparmor.d/yantrad-checkout
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -s)" = Linux ] || { echo "This is for Linux. On a Mac, start with: make setup" >&2; exit 1; }
packages=(g++ cmake ninja-build libsqlite3-dev bubblewrap python3-venv python3-dev git make libegl1 libosmesa6)
missing=()
for p in "${packages[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
profile=/etc/apparmor.d/yantrad-checkout
restricted="$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)"
wanted="$(sed -e "s|^profile yantrad /[^ ]*|profile yantrad-checkout \"$PWD/build/{debug,release}/yantrad\"|" -e 's|<local/yantrad>|<local/yantrad-checkout>|' os/installation/files/yantrad.apparmor)"

if [ "${1:-}" = --check ]; then
  [ ${#missing[@]} -eq 0 ] && echo "Packages: complete" || echo "Packages missing: ${missing[*]}"
  if [ "$restricted" = 0 ]; then echo "Sandbox: allowed by this system"
  elif [ "$(cat $profile 2>/dev/null)" = "$wanted" ]; then echo "Sandbox: allowed by $profile"
  else echo "Sandbox: needs a profile"; exit 1; fi
  [ ${#missing[@]} -eq 0 ]
  exit
fi
[ "$(id -u)" = 0 ] || { echo "Run it with sudo." >&2; exit 1; }
if [ ${#missing[@]} -gt 0 ]; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends "${missing[@]}"
fi
if [ "$restricted" != 0 ]; then
  printf '%s\n' "$wanted" >"$profile"
  apparmor_parser -r "$profile"
  echo "The runtime in $PWD may use bubblewrap now"
fi
echo "Ready. Go on with: make setup"

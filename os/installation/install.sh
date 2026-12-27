#!/usr/bin/env bash
# Installs this release of YantraStack on Ubuntu 24.04, ARM64 or x86-64, next to what is already there.
#
#   sudo ./install.sh              install the packages it needs, the release and the services, then ask for a name and an account
#   sudo ./install.sh --firewall   also close every port except SSH, Studio and the name service
#   sudo ./install.sh --image      while a system image is built: start nothing
#   sudo ./install.sh --remove     stop and remove everything except the data in /var/lib/yantrastack
#
# A newer release is installed with: sudo yantra update FILE.yup
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
units=(yantra-boot.service yantrad.service yantra-setup.service yantra-api.service yantra-health.service yantra-update.path yantra-recovery.service)
fail() { echo "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail "Run it with sudo."

if [ "${1:-}" = --remove ]; then
  systemctl disable --now "${units[@]}" yantra-update.service 2>/dev/null || true
  for unit in "${units[@]}" yantra-update.service; do rm -f "/etc/systemd/system/$unit"; done
  if [ -e /etc/apparmor.d/yantrad ]; then apparmor_parser -R /etc/apparmor.d/yantrad 2>/dev/null || true; fi
  rm -f /etc/apparmor.d/yantrad /etc/sudoers.d/yantrastack /etc/polkit-1/rules.d/50-yantrastack.rules /etc/udev/rules.d/70-yantrastack.rules \
    /etc/avahi/services/yantrastack.service /etc/issue.d/yantrastack.issue /usr/lib/sysusers.d/yantrastack.conf /usr/lib/tmpfiles.d/yantrastack.conf /usr/bin/yantra /usr/share/bash-completion/completions/yantra
  rm -rf /opt/yantrastack /usr/lib/yantrastack /var/lib/yantrastack-system /var/cache/yantrastack
  systemctl daemon-reload
  echo "YantraStack is removed. Its data is still in /var/lib/yantrastack, and its settings in /etc/yantrastack."
  exit
fi

# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}-${VERSION_ID:-}" = ubuntu-24.04 ] || fail "This release is made for Ubuntu 24.04, and this is ${PRETTY_NAME:-another system}."
version="$(cat "$here/VERSION")" target="$(cat "$here/TARGET")"
case "$target-$(uname -m)" in linux-arm64-aarch64 | linux-x86_64-x86_64) ;; *) fail "This release is for $target, and this computer is $(uname -m)." ;; esac
[ -e /opt/yantrastack/current ] && fail "YantraStack is installed already. Update it with: sudo yantra update FILE.yup"

packages=(python3 python3-venv libsqlite3-0 bubblewrap libegl1 libgl1 libosmesa6 polkitd sudo avahi-daemon libnss-mdns cloud-guest-utils nftables openssh-server ca-certificates)
missing=()
for p in "${packages[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if [ ${#missing[@]} -gt 0 ]; then
  echo "Installing from Ubuntu: ${missing[*]}"
  apt-get update -q >/dev/null
  DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends "${missing[@]}" >/dev/null
fi

echo "Installing YantraStack $version"
release="/opt/yantrastack/releases/$version"
mkdir -p "$release"
cp -R "$here/." "$release/"
chown -R root:root /opt/yantrastack
python3 -m venv "$release/python"
"$release/python/bin/python" -m pip install --quiet --no-index --no-deps "$release"/wheels/*.whl
find "$release/wheels" -name '*.whl' -delete # installed now, and more than 100 MB
ln -sfn "releases/$version" /opt/yantrastack/current
/opt/yantrastack/current/share/system/apply.sh
systemd-sysusers yantrastack.conf
systemd-tmpfiles --create yantrastack.conf
mkdir -p /etc/nftables.d
for key in "$here"/keys/release*.pub; do if [ -e "$key" ]; then install -m 644 "$key" /etc/yantrastack/keys/trusted/; fi; done
if [ "${1:-}" = --image ] || [ "${1:-}" = --firewall ]; then
  install -m 644 "$release/share/system/files/nftables.conf" /etc/nftables.conf
  systemctl enable --quiet nftables.service
fi
systemctl enable --quiet "${units[@]}"
[ "${1:-}" = --image ] && exit

[ "${1:-}" = --firewall ] && systemctl restart nftables.service
udevadm trigger --subsystem-match=tty --subsystem-match=gpio --subsystem-match=i2c-dev --subsystem-match=spidev --subsystem-match=leds || true
systemctl start yantra-boot.service yantra-update.path
if [ -t 0 ]; then
  yantra setup
else
  echo "Now give this computer a name and an account: sudo yantra setup"
fi

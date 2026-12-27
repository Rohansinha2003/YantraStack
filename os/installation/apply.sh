#!/bin/sh
# Puts the system files of this release in place: services, rules, the command "yantra". Runs as root when a release
# is installed, updated or taken back. Running it again changes nothing.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
root="${1:-}" # another root folder, for tests

put() { # MODE SOURCE TARGET
  mkdir -p "$root$(dirname "$3")"
  cp "$2" "$root$3.new" && chmod "$1" "$root$3.new" && mv "$root$3.new" "$root$3"
}
for unit in "$here"/systemd/*; do put 644 "$unit" "/etc/systemd/system/$(basename "$unit")"; done
put 755 "$here/guard" /usr/lib/yantrastack/guard
put 755 "$here/recovery" /usr/lib/yantrastack/recovery
put 755 "$here/files/yantra" /usr/bin/yantra
put 644 "$here/files/yantra.completion" /usr/share/bash-completion/completions/yantra
put 440 "$here/files/yantra.sudoers" /etc/sudoers.d/yantrastack
put 644 "$here/files/yantra.polkit" /etc/polkit-1/rules.d/50-yantrastack.rules
put 644 "$here/files/yantra.sysusers" /usr/lib/sysusers.d/yantrastack.conf
put 644 "$here/files/yantra.tmpfiles" /usr/lib/tmpfiles.d/yantrastack.conf
put 644 "$here/files/yantra.rules" /etc/udev/rules.d/70-yantrastack.rules
if [ -d "$root/etc/apparmor.d" ]; then put 644 "$here/files/yantrad.apparmor" /etc/apparmor.d/yantrad; fi
if [ -d "$root/etc/avahi/services" ]; then put 644 "$here/files/yantra.avahi" /etc/avahi/services/yantrastack.service; fi
[ -z "$root" ] || exit 0

if [ -d /run/systemd/system ]; then
  systemctl daemon-reload
  if [ -e /etc/apparmor.d/yantrad ] && [ -e /sys/module/apparmor/parameters/enabled ]; then apparmor_parser -r /etc/apparmor.d/yantrad; fi
  udevadm control --reload 2>/dev/null || true
fi

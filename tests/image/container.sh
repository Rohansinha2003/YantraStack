#!/usr/bin/env bash
# Starts the system of a finished image in a container of systemd-nspawn, does the first setup from a file, and checks that
# nothing failed. For images whose computer is not here, such as the one for the Raspberry Pi: everything above the kernel
# runs. The boot loader, the kernel and all hardware do not, so this does not replace a start on the real computer.
#
#   sudo tests/image/container.sh dist/yantrastack-VERSION-rpi.img.xz
#
# It needs Linux, the packages systemd-container and xz-utils, and about 6 GB in /var/tmp. It works on a copy.
set -euo pipefail
image="${1:-}"
[ -f "$image" ] || { sed -n '2,8s/^# \{0,1\}//p' "$0"; exit 2; }
[ "$(id -u)" = 0 ] && [ "$(uname -s)" = Linux ] || { echo "Run it on Linux with sudo." >&2; exit 1; }
for tool in systemd-nspawn systemd-run xz losetup jq; do command -v "$tool" >/dev/null || { echo "$tool is missing. Install: systemd-container xz-utils jq" >&2; exit 1; }; done

name=yantra-image-test password="correct horse battery"
work="$(mktemp -d /var/tmp/yantra-container.XXXXXX)"
root="$work/root" loop="" container=""
mkdir "$root"
clean() {
  set +e
  [ -n "$container" ] && kill -0 "$container" 2>/dev/null && { machinectl terminate "$name" 2>/dev/null; wait "$container"; }
  mountpoint -q "$root" && umount -R "$root"
  [ -n "$loop" ] && losetup -d "$loop"
  rm -rf --one-file-system "${work:?}"
}
trap clean EXIT
step() { printf '%s  %s\n' "$(date +%H:%M:%S)" "$*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
inside() { systemd-run --machine="$name" --quiet --wait --pipe --collect --setenv=YANTRA_HOME=/var/lib/yantrastack -- "$@" </dev/null; }
until_true() { # SECONDS WHAT COMMAND...
  local end=$((SECONDS + $1)) what="$2"
  shift 2
  until "$@" >/dev/null 2>&1; do
    [ "$SECONDS" -lt "$end" ] || { tail -30 "$work/console.txt" >&2; fail "$what"; }
    kill -0 "$container" 2>/dev/null || { tail -30 "$work/console.txt" >&2; fail "The container ended while waiting: $what"; }
    sleep 0.5
  done
}

step "Unpacking"
xz -dc -T0 "$image" >"$work/disk.img"
loop="$(losetup --find --show --partscan "$work/disk.img")"
udevadm settle 2>/dev/null || sleep 1
case "$image" in
  *-rpi.*) main="${loop}p2" small="${loop}p1" boot=/boot/firmware ;;
  *) main="${loop}p1" small="${loop}p15" boot=/boot/efi ;;
esac
mount "$main" "$root"
[ "$boot" = /boot/firmware ] || mount "${loop}p16" "$root/boot"
mount "$small" "$root$boot"

step "Files on the card"
[ -s "$root$boot/yantra-setup.example.json" ] && [ -s "$root$boot/README.txt" ] || fail "The boot partition has no example for the setup"
if [ "$boot" = /boot/firmware ]; then
  [ "$(wc -l <"$root$boot/cmdline.txt")" -le 1 ] || fail "cmdline.txt has more than one line, and the firmware reads only the first"
  grep -q 'root=LABEL=writable.* panic=10 fsck.repair=yes' "$root$boot/cmdline.txt" || fail "cmdline.txt: $(cat "$root$boot/cmdline.txt")"
  for file in config.txt vmlinuz initrd.img bcm2712-rpi-5-b.dtb bcm2711-rpi-4-b.dtb; do [ -s "$root$boot/$file" ] || fail "$file is missing in the boot partition"; done
  [ ! -e "$root$boot/user-data" ] || fail "The files for cloud-init are still there, and nothing reads them"
  [ "$(blkid -s LABEL -o value "$main")" = writable ] || fail "The kernel looks for a partition named writable"
fi
grep -q 'LABEL=\|UUID=' "$root/etc/fstab" || fail "fstab does not name the partitions"
[ "$(readlink "$root/opt/yantrastack/current")" ] || fail "No release is in use"
[ ! -s "$root/etc/machine-id" ] || [ "$(cat "$root/etc/machine-id")" = uninitialized ] || fail "Every computer would get the same machine-id"
! compgen -G "$root/etc/ssh/ssh_host_*key" >/dev/null || fail "Every computer would get the same SSH keys"

jq --arg password "$password" '.name = "robot-7" | .account.password = $password | .account.ssh_keys = [] | del(.network)' \
  os/installation/yantra-setup.example.json >"$root$boot/yantra-setup.json" 2>/dev/null ||
  jq --arg password "$password" '.name = "robot-7" | .account.password = $password | .account.ssh_keys = [] | del(.network)' \
    "$root$boot/yantra-setup.example.json" >"$root$boot/yantra-setup.json"

step "Start and first setup from the file"
# Two things cannot work without the computer: the list of partitions, which are not visible in a container, and the check
# for new firmware of the Raspberry Pi, which asks its chip.
systemd-nspawn --quiet --boot --machine="$name" --directory="$root" --network-veth --console=read-only --bind-ro=/dev/null:/etc/fstab \
  systemd.mask=rpi-eeprom-update.service >"$work/console.txt" 2>&1 </dev/null &
container=$!
began=$SECONDS
until_true 180 "The system did not start" inside true
until_true 180 "The first setup did not finish" test ! -e "$root$boot/yantra-setup.json"
[ ! -e "$root$boot/yantra-setup-error.txt" ] || fail "$(cat "$root$boot/yantra-setup-error.txt")"
until_true 120 "The runtime does not answer" inside /usr/bin/yantra --json status
until_true 120 "Studio does not answer" inside curl -fsk -o /dev/null https://localhost/
step "Studio answered after $((SECONDS - began)) s"

step "Nothing failed"
until_true 120 "The start did not end" sh -c "systemctl --machine=$name is-system-running | grep -qE 'running|degraded'"
failed="$(systemctl --machine="$name" --failed --no-legend --plain | awk '{print $1}' | tr '\n' ' ')"
[ -z "$failed" ] || { for unit in $failed; do journalctl --machine="$name" -u "$unit" --no-pager -n 12 >&2; done; fail "Services failed: $failed"; }
[ "$(cat "$root/etc/hostname")" = robot-7 ] || fail "The name was not set"
inside id asha >/dev/null || fail "The account was not made"
inside /usr/bin/yantra --json doctor >"$work/doctor.json" || true
bad="$(jq -r '.[] | select(.result == "fail") | .message' "$work/doctor.json")"
[ -z "$bad" ] || fail "Doctor: $bad"
devices="$(inside /usr/bin/yantra --json devices | jq length)"
[ "$devices" -ge 8 ] || fail "Expected the simulated machines, got $devices"

step "$(inside /usr/bin/yantra version | tr '\n' ' ')"
step "$(inside systemd-analyze time | head -1)"
step "Listening: $(inside ss -Hltn | awk '{print $4}' | sort -u | tr '\n' ' ')"

step "Shutdown"
systemctl --machine="$name" poweroff 2>/dev/null || true
wait "$container" || fail "The container did not end in order"
container=""
sync
umount -R "$root"
[ "$(LC_ALL=C grep -acF "$password" "$small")" = 0 ] || fail "The password can still be read on the boot partition"
step "ok: files, first setup, services, $devices machines, no password left behind"

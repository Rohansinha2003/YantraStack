#!/usr/bin/env bash
# Builds a system image: Ubuntu 24.04 with a release of YantraStack, ready for its first start.
#
#   sudo os/images/build.sh TARGET RELEASE.tar.gz OUTPUT-FOLDER
#
#   TARGET   rpi      Raspberry Pi 5 and 4, 64 bit
#            amd64    PCs with UEFI or BIOS, and virtual machines
#            arm64    virtual machines with UEFI on ARM processors
#
# It runs on Linux as root, because it mounts the image it is making. It writes files and never to a disk: writing an
# image to a card or a drive is left to you, with a tool that shows you which one. scripts/image.sh does the rest on a Mac.
set -euo pipefail
cd "$(dirname "$0")/../.."
target="${1:-}" release="${2:-}" output="${3:-}"
case "$target" in
  rpi) base='ubuntu-24.04.5-preinstalled-server-arm64+raspi.img.xz' from=https://cdimage.ubuntu.com/releases/24.04/release arch=aarch64 size=6 ;;
  amd64) base=noble-server-cloudimg-amd64.img from=https://cloud-images.ubuntu.com/noble/20261215 arch=x86_64 size=6 ;;
  arm64) base=noble-server-cloudimg-arm64.img from=https://cloud-images.ubuntu.com/noble/20261215 arch=aarch64 size=5 ;;
  *) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
[ "$(id -u)" = 0 ] && [ "$(uname -s)" = Linux ] || { echo "Run it on Linux with sudo." >&2; exit 1; }
[ -f "$release" ] || { echo "There is no release at $release. Build one with: scripts/package.sh" >&2; exit 1; }
[ -d "$output" ] || { echo "$output is not a folder." >&2; exit 1; }
for tool in losetup growpart resize2fs xz fstrim python3; do command -v "$tool" >/dev/null || { echo "$tool is missing. Install: cloud-guest-utils e2fsprogs xz-utils util-linux python3" >&2; exit 1; }; done
if [ "$arch" != "$(uname -m)" ] && ! grep -lqs enabled /proc/sys/fs/binfmt_misc/{rosetta,qemu-"$arch"}; then
  echo "This computer cannot run $arch programs. Install: qemu-user-static" >&2
  exit 1
fi
version="$(tar xzOf "$release" VERSION)"
name="yantrastack-$version-$target"
cache="${YANTRA_IMAGE_CACHE:-/var/cache/yantrastack}" work="$(mktemp -d /var/tmp/yantra-image.XXXXXX)"
root="$work/root" loop=""
mkdir -p "$cache" "$root"

clean() {
  set +e
  mountpoint -q "$root" && umount -R "$root"
  [ -n "$loop" ] && losetup -d "$loop"
  rm -rf --one-file-system "${work:?}"
}
trap clean EXIT
step() { printf '%s  %s\n' "$(date +%H:%M:%S)" "$*"; }

step "1/6 Ubuntu"
sum="$(awk -v f="*$base" '$2 == f {print $1}' os/images/base.sums)"
if ! echo "$sum  $cache/$base" | sha256sum --check --status 2>/dev/null; then
  curl -fsSL -o "$cache/$base" "$from/$base"
  echo "$sum  $cache/$base" | sha256sum --check
fi
image="$work/$name.img"
case "$base" in
  *.xz) xz -dc -T0 "$cache/$base" >"$image" && truncate -s "${size}G" "$image" ;;
  *) python3 -I os/vm/qcow2.py "$cache/$base" "$image" "$size" ;;
esac

step "2/6 Mounting"
loop="$(losetup --find --show --partscan "$image")"
udevadm settle 2>/dev/null || sleep 1
case "$target" in
  rpi) main=2 ;;
  *) main=1 ;;
esac
growpart "$loop" $main >/dev/null
e2fsck -fp "${loop}p$main" >/dev/null || [ $? -le 1 ]
resize2fs "${loop}p$main" >/dev/null 2>&1
mount "${loop}p$main" "$root"
if [ "$target" = rpi ]; then
  boot=/boot/firmware
  mount "${loop}p1" "$root$boot"
else
  boot=/boot/efi
  mount "${loop}p16" "$root/boot"
  mount "${loop}p15" "$root$boot"
fi
for folder in dev dev/pts proc sys; do mount --bind "/$folder" "$root/$folder"; done
mount -t tmpfs tmpfs "$root/run"
mkdir -p "$cache/apt-$target"
mount --bind "$cache/apt-$target" "$root/var/cache/apt/archives" # downloads are kept for the next time
mkdir -p "$root/run/systemd/resolve"
grep -v '^nameserver 127\.' /run/systemd/resolve/resolv.conf >"$root/run/systemd/resolve/stub-resolv.conf" 2>/dev/null || cp /etc/resolv.conf "$root/run/systemd/resolve/stub-resolv.conf"
printf '#!/bin/sh\nexit 101\n' >"$root/usr/sbin/policy-rc.d" # nothing starts while the image is made
chmod +x "$root/usr/sbin/policy-rc.d"
inside() { chroot "$root" env -i NEEDRESTART_SUSPEND=1 PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 HOME=/root DEBIAN_FRONTEND=noninteractive "$@"; }

step "3/6 Packages"
inside apt-get update -q >/dev/null
# The first setup belongs to YantraStack, which needs no cloud, and services that a robot does not need only slow the start.
inside apt-get purge -qy --auto-remove cloud-init snapd multipath-tools open-iscsi landscape-common pollinate motd-news-config >/dev/null 2>&1
if [ "$target" = amd64 ]; then # the kernel of cloud images has no drivers for real computers
  inside apt-get install -qy --no-install-recommends linux-image-generic grub-efi-amd64-signed shim-signed >/dev/null
  inside sh -c 'dpkg-query -W -f "\${Package}\n" "linux-*-virtual" 2>/dev/null | xargs -r apt-get purge -qy >/dev/null 2>&1; true'
fi
inside apt-get install -qy --no-install-recommends wpasupplicant iw rfkill usbutils i2c-tools >/dev/null

step "4/6 YantraStack $version"
mkdir "$root/root/release"
tar xzf "$release" -C "$root/root/release"
inside /root/release/install.sh --image
rm -rf --one-file-system "${root:?}/root/release"

step "5/6 Settings"
touch "$root/etc/yantrastack/first-start"
echo yantra >"$root/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 yantra\n::1 ip6-localhost ip6-loopback\nff02::1 ip6-allnodes\nff02::2 ip6-allrouters\n' >"$root/etc/hosts"
rm -f "$root"/etc/netplan/*.yaml
install -m 600 /dev/stdin "$root/etc/netplan/50-yantrastack-default.yaml" <<'YAML'
# Every cable connection asks for an address. The first setup adds 60-yantrastack.yaml.
network:
  version: 2
  ethernets:
    cable: {match: {name: "e*"}, dhcp4: true, optional: true}
YAML
mkdir -p "$root/etc/systemd/journald.conf.d" "$root/etc/systemd/system/systemd-networkd-wait-online.service.d"
printf '[Journal]\nStorage=persistent\nSystemMaxUse=300M\n' >"$root/etc/systemd/journald.conf.d/yantrastack.conf"
printf '[Service]\nExecStart=\nExecStart=/usr/lib/systemd/systemd-networkd-wait-online --any --timeout=20\n' >"$root/etc/systemd/system/systemd-networkd-wait-online.service.d/yantrastack.conf"
inside passwd --quiet --lock root
cp os/installation/yantra-setup.example.json os/installation/README.txt "$root$boot/"
if [ "$target" = rpi ]; then
  sed -i '1s/ *$/ panic=10/' "$root$boot/cmdline.txt"
else
  rm -f "$root"/etc/default/grub.d/50-cloudimg-settings.cfg "$root"/etc/default/grub.d/40-force-partuuid.cfg
  sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=3/' -e 's/^GRUB_TIMEOUT_STYLE=.*/GRUB_TIMEOUT_STYLE=menu/' \
    -e 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=""/' -e 's/^GRUB_CMDLINE_LINUX=.*/GRUB_CMDLINE_LINUX="console=ttyS0 console=hvc0 console=tty1 panic=10"/' "$root/etc/default/grub"
  echo 'GRUB_DISABLE_OS_PROBER=true' >>"$root/etc/default/grub"
  install -m 755 os/images/grub-recovery "$root/etc/grub.d/42_yantrastack"
  inside update-grub >/dev/null 2>&1
fi
# shellcheck disable=SC2016  # dpkg fills in these names
inside dpkg-query -W -f '${Package} ${Version}\n' >"$work/$name.packages.txt"

# Every computer makes its own identity: names of the machine, keys, seeds.
umount "$root/var/cache/apt/archives"
inside apt-get clean
rm -f "$root/usr/sbin/policy-rc.d" "$root/var/lib/dbus/machine-id" "$root"/etc/ssh/ssh_host_* "$root/var/lib/systemd/random-seed" "$root"/var/log/*.log "$root/root/.bash_history"
rm -rf --one-file-system "${root:?}"/var/lib/apt/lists "${root:?}"/var/log/journal "${root:?}"/var/lib/cloud
mkdir -p "$root/var/lib/apt/lists/partial" "$root/var/log/journal"
: >"$root/etc/machine-id"
find "$root/tmp" "$root/var/tmp" -mindepth 1 -delete
fstrim "$root"
umount -R "$root"
e2fsck -fp "${loop}p$main" >/dev/null || [ $? -le 1 ]
losetup -d "$loop"
loop=""

step "6/6 Compressing"
xz -T0 -3 -c "$image" >"$output/$name.img.xz"
cp "$work/$name.packages.txt" "$output/"
(cd "$output" && sha256sum "$name.img.xz" >"$name.img.xz.sha256")
cat >"$output/$name.json" <<JSON
{
  "schema": "yantra.image/v1", "version": "$version", "target": "$target",
  "image": {"file": "$name.img.xz", "sha256": "$(cut -d' ' -f1 "$output/$name.img.xz.sha256")", "bytes": $(stat -c %s "$output/$name.img.xz"), "unpacked_bytes": $(stat -c %s "$image")},
  "ubuntu": {"file": "$base", "sha256": "$sum"},
  "release": {"file": "$(basename "$release")", "sha256": "$(sha256sum "$release" | cut -d' ' -f1)"},
  "packages": "$name.packages.txt"
}
JSON
echo "Ready: $output/$name.img.xz, $(($(stat -c %s "$output/$name.img.xz") / 1000000)) MB"

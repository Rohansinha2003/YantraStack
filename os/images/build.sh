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
for tool in losetup growpart resize2fs fatlabel xz fstrim python3; do command -v "$tool" >/dev/null || { echo "$tool is missing. Install: cloud-guest-utils e2fsprogs dosfstools xz-utils util-linux python3" >&2; exit 1; }; done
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
quietly() { "$@" >"$work/log" 2>&1 || { tail -20 "$work/log" >&2; return 1; }; } # says something only if it fails

step "1/6 Ubuntu"
sum="$(awk -v f="*$base" '$2 == f {print $1}' os/images/base.sums)"
if ! echo "$sum  $cache/$base" | sha256sum --check --status 2>/dev/null; then
  curl -fsSL --retry 5 --continue-at - -o "$cache/$base.part" "$from/$base" # goes on where an interrupted one ended
  echo "$sum  $cache/$base.part" | sha256sum --check || { rm -f "${cache:?}/$base.part"; exit 1; }
  mv "$cache/$base.part" "$cache/$base"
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
if [ "$target" != rpi ]; then
  # Every image made from the same Ubuntu would carry the same names. With two of them in one computer, for example on
  # a USB drive and on its disk, the wrong one would start.
  old_boot="$(blkid -s UUID -o value "${loop}p16")"
  e2fsck -fp "${loop}p16" >/dev/null || [ $? -le 1 ]
  tune2fs -U random "${loop}p$main" >/dev/null
  tune2fs -U random "${loop}p16" >/dev/null
  fatlabel -i "${loop}p15" "$(od -An -N4 -tx4 /dev/urandom | tr -d ' ')" >/dev/null
  udevadm settle 2>/dev/null || sleep 1
fi
mount "${loop}p$main" "$root"
if [ "$target" = rpi ]; then
  boot=/boot/firmware
  mkdir -p "$root$boot" # Ubuntu makes it at the first start
  mount "${loop}p1" "$root$boot"
else
  boot=/boot/efi
  mount "${loop}p16" "$root/boot"
  mount "${loop}p15" "$root$boot"
  id_of() { blkid -c /dev/null -s UUID -o value "${loop}p$1"; }
  sed -i -e "s/^LABEL=cloudimg-rootfs/UUID=$(id_of $main)/" -e "s/^LABEL=BOOT/UUID=$(id_of 16)/" -e "s/^LABEL=UEFI/UUID=$(id_of 15)/" "$root/etc/fstab"
  sed -i "s/$old_boot/$(id_of 16)/" "$root$boot/EFI/ubuntu/grub.cfg"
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
quietly inside apt-get update -q
# The first setup belongs to YantraStack, which needs no cloud, and services that a robot does not need only slow the start.
quietly inside apt-get purge -qy --auto-remove cloud-init snapd multipath-tools open-iscsi landscape-common pollinate motd-news-config
if [ "$target" = amd64 ]; then # the kernel of cloud images has no drivers for real computers
  quietly inside apt-get install -qy --no-install-recommends linux-image-generic grub-efi-amd64-signed shim-signed
  # The kernel of the cloud image goes away. With both, the one without drivers might start. Ubuntu refuses to remove the
  # kernel that runs at the moment, and takes the one of the building computer for it if the version is the same.
  echo 'linux-base linux-base/removing-running-kernel boolean false' | inside debconf-set-selections
  # shellcheck disable=SC2016  # dpkg fills in these names
  kernel="$(inside dpkg-query -W -f '${Depends}' linux-image-generic | grep -oE 'linux-image-[0-9.]+-[0-9]+' | head -1)"
  # shellcheck disable=SC2016
  others="$(inside dpkg-query -W -f '${Package}\n' | awk -v keep="${kernel#linux-image-}" '/^linux-(image|modules|modules-extra|headers|tools)-[0-9]|^linux-.*virtual/ && !index($0, keep)' | tr '\n' ' ')"
  # shellcheck disable=SC2086  # several names
  if [ -n "$others" ]; then quietly inside apt-get purge -qy --auto-remove $others; fi
  [ "$(find "$root/boot" -maxdepth 1 -name 'vmlinuz-*' | wc -l)" = 1 ] || { echo "The image should have one kernel: $(ls "$root/boot")" >&2; exit 1; }
fi
quietly inside apt-get install -qy --no-install-recommends wpasupplicant iw rfkill usbutils i2c-tools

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
    cable: {match: {name: "e*"}, dhcp4: true, dhcp-identifier: mac, optional: true}
YAML
mkdir -p "$root/etc/systemd/journald.conf.d" "$root/etc/systemd/system.conf.d" "$root/etc/systemd/system/systemd-networkd-wait-online.service.d"
printf '# If the whole system hangs, the watchdog in the processor starts it again (a Raspberry Pi waits 15 s at most).\n[Manager]\nRuntimeWatchdogSec=14s\nRebootWatchdogSec=2min\n' >"$root/etc/systemd/system.conf.d/yantrastack.conf"
printf '[Journal]\nStorage=persistent\nSystemMaxUse=300M\n' >"$root/etc/systemd/journald.conf.d/yantrastack.conf"
printf '[Service]\nExecStart=\nExecStart=/usr/lib/systemd/systemd-networkd-wait-online --any --timeout=20\n' >"$root/etc/systemd/system/systemd-networkd-wait-online.service.d/yantrastack.conf"
inside passwd --quiet --lock root
cp os/installation/yantra-setup.example.json os/installation/README.txt "$root$boot/"
# Nobody stands next to a robot to answer: after a crash of the kernel it starts again, and a file system that was
# damaged by a power cut is repaired without asking.
alone="panic=10 fsck.repair=yes"
if [ "$target" = rpi ]; then
  sed -i "1s/ *\$/ $alone/" "$root$boot/cmdline.txt"
  rm -f "$root$boot"/{user-data,meta-data,network-config} # for cloud-init, which is gone
else
  rm -f "$root"/etc/default/grub.d/50-cloudimg-settings.cfg "$root"/etc/default/grub.d/40-force-partuuid.cfg
  sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=3/' -e 's/^GRUB_TIMEOUT_STYLE=.*/GRUB_TIMEOUT_STYLE=menu/' \
    -e 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=""/' -e "s/^GRUB_CMDLINE_LINUX=.*/GRUB_CMDLINE_LINUX=\"console=ttyS0 console=hvc0 console=tty1 $alone\"/" "$root/etc/default/grub"
  printf 'GRUB_DISABLE_OS_PROBER=true\nGRUB_RECORDFAIL_TIMEOUT=3\n' >>"$root/etc/default/grub"
  install -m 755 os/images/grub-recovery "$root/etc/grub.d/42_yantrastack"
  quietly inside update-grub
  if [ "$target" = amd64 ]; then quietly inside grub-install --target=i386-pc "$loop"; fi # for PCs without UEFI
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

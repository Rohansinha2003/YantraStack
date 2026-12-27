#!/usr/bin/env bash
# A small Ubuntu machine for everything that needs Linux: the sandbox of the runtime, the system image, ROS 2 from apt.
# For Macs with Apple silicon. On Linux you do not need it. Everything lives in .tools/vm, about 3 GB to start with.
#
#   scripts/vm.sh setup            download Ubuntu, check it, and create the machine
#   scripts/vm.sh start | stop     boot it in the background, or shut it down
#   scripts/vm.sh run COMMAND...   copy the project into it (~/yantrastack) and run a command there
#   scripts/vm.sh ssh [COMMAND]    log in, or run a command, without copying
#   scripts/vm.sh delete           remove the machine and its disk
#
# YANTRA_VM_MEMORY (3072 MB) and YANTRA_VM_CPUS (6) change its size at the next start.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -s)-$(uname -m)" = Darwin-arm64 ] || { echo "This machine is for Macs with Apple silicon." >&2; exit 1; }
serial=20261215
image=noble-server-cloudimg-arm64.img
sum=$(awk -v f="*$image" '$2 == f {print $1}' os/images/base.sums)
dir=.tools/vm name=yantra-dev
mkdir -p "$dir"

running() { [ -s "$dir/pid" ] && kill -0 "$(cat "$dir/pid")" 2>/dev/null; }

address() { # macOS writes down which address it gave to which name; the newest one counts
  awk -v want="$name" '$1 == "{" {n = i = l = ""} {split($0, a, "="); k = a[1]; gsub(/[ \t]/, "", k)}
    k == "name" {n = a[2]} k == "ip_address" {i = a[2]} k == "lease" {l = a[2]}
    $1 == "}" && n == want {print l, i}' /var/db/dhcpd_leases 2>/dev/null | sort | tail -1 | cut -d' ' -f2
}

login() {
  ssh -q -i "$dir/key" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=5 -o ServerAliveInterval=15 "yantra@$(address)" "$@"
}

tool() {
  if [ ! -x "$dir/vm" ] || [ os/vm/vm.swift -nt "$dir/vm" ]; then
    echo "Compiling the virtual machine program"
    swiftc -O -o "$dir/vm" os/vm/vm.swift
    codesign --force --sign - --entitlements os/vm/vm.entitlements "$dir/vm" 2>/dev/null
  fi
}

setup() {
  [ -e "$dir/disk.raw" ] && { echo "The machine exists. Delete it first with: scripts/vm.sh delete" >&2; exit 1; }
  tool
  if ! echo "$sum  $dir/$image" | shasum -a 256 -c - >/dev/null 2>&1; then
    curl -fL -C - -o "$dir/$image" "https://cloud-images.ubuntu.com/noble/$serial/$image"
    echo "$sum  $dir/$image" | shasum -a 256 -c -
  fi
  echo "Creating the disk"
  python3 -I os/vm/qcow2.py "$dir/$image" "$dir/disk.raw" 32
  [ -f "$dir/key" ] || ssh-keygen -q -t ed25519 -N "" -C "$name" -f "$dir/key"
  rm -rf "$dir/seed" "$dir/seed.iso" "$dir/efi.bin"
  mkdir -p "$dir/seed"
  printf 'instance-id: %s-%s\nlocal-hostname: %s\n' "$name" "$(date +%s)" "$name" >"$dir/seed/meta-data"
  cat >"$dir/seed/user-data" <<YAML
#cloud-config
users:
  - name: yantra
    uid: 501
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    ssh_authorized_keys: ["$(cat "$dir/key.pub")"]
ssh_pwauth: false
bootcmd: # what the kernel says goes to the console log
  - sed -i 's/^GRUB_CMDLINE_LINUX=.*/GRUB_CMDLINE_LINUX="console=hvc0 panic=10"/' /etc/default/grub /etc/default/grub.d/50-cloudimg-settings.cfg && update-grub
mounts:
  - [src, /mnt/src, virtiofs, "ro,nofail", "0", "0"]
  - [out, /mnt/out, virtiofs, "nofail", "0", "0"]
YAML
  hdiutil makehybrid -quiet -iso -joliet -default-volume-name cidata -o "$dir/seed.iso" "$dir/seed"
  echo "Ready. Start it with: scripts/vm.sh start"
}

start() {
  running && { echo "It runs already."; return; }
  [ -e "$dir/disk.raw" ] || setup
  tool
  mkdir -p "$dir/out"
  options=(--disk "$dir/disk.raw" --disk "$dir/seed.iso:ro" --efi "$dir/efi.bin" --mac 5e:2a:11:0c:7e:01 --share "src=$PWD:ro" --share "out=$PWD/$dir/out"
    --memory "${YANTRA_VM_MEMORY:-3072}" --cpus "${YANTRA_VM_CPUS:-6}" --serial "$dir/console.log")
  [ -e /Library/Apple/usr/libexec/oah/RosettaLinux/rosetta ] && options+=(--rosetta)
  nohup "$dir/vm" "${options[@]}" >"$dir/vm.log" 2>&1 </dev/null &
  echo $! >"$dir/pid"
  for _ in $(seq 120); do
    running || { cat "$dir/vm.log" >&2; exit 1; }
    if login true 2>/dev/null; then echo "Ready at $(address)"; return; fi
    sleep 1
  done
  echo "It did not answer. Its console: $dir/console.log" >&2
  exit 1
}

stop() {
  running || { echo "It does not run."; return; }
  kill "$(cat "$dir/pid")" # presses the power button
  for _ in $(seq 40); do running || { rm -f "$dir/pid"; echo "Stopped"; return; }; sleep 1; done
  echo "It does not shut down. Use: kill -9 $(cat "$dir/pid")" >&2
  exit 1
}

rosetta() { # lets the machine run programs for PCs, if macOS has what it takes
  running || start
  # shellcheck disable=SC2016
  login '[ -e /mnt/rosetta/rosetta ] || { sudo mkdir -p /mnt/rosetta && sudo mount -t virtiofs rosetta /mnt/rosetta; } 2>/dev/null
    [ -e /mnt/rosetta/rosetta ] || { echo "Rosetta for Linux is missing. Install it on the Mac: softwareupdate --install-rosetta" >&2; exit 1; }
    [ -e /proc/sys/fs/binfmt_misc/rosetta ] || printf %s ":rosetta:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x3e\x00:\xff\xff\xff\xff\xff\xfe\xfe\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/mnt/rosetta/rosetta:OCF" | sudo tee /proc/sys/fs/binfmt_misc/register >/dev/null'
}

case "${1:-}" in
  rosetta) rosetta ;;
  program) tool ;; # only compile the program that runs machines, for tests/image/boot.py
  setup) setup ;;
  start) start ;;
  stop) stop ;;
  ssh) shift; login "$@" ;;
  run)
    shift
    running || start
    # shellcheck disable=SC2016
    login 'command -v rsync >/dev/null || sudo apt-get install -qy rsync >/dev/null; rsync -a --delete --exclude-from=/mnt/src/os/vm/exclude /mnt/src/ ~/yantrastack/'
    printf -v command '%q ' "$@"
    login "cd ~/yantrastack && $command"
    ;;
  delete)
    running && stop
    rm -rf "$dir/disk.raw" "$dir/seed" "$dir/seed.iso" "$dir/efi.bin" "$dir/out" "$dir/console.log" "$dir/vm.log" "$dir/pid"
    echo "Deleted. The download stays in $dir/$image."
    ;;
  *) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac

# YantraStack as the operating system of a robot's computer

YantraStack runs on Ubuntu 24.04. You can write a ready-made system image to a card or drive, or install a release on an Ubuntu that you already have. Both give the same result: the runtime, Studio and the command line start with the computer, updates are signed and undo themselves if they do not work, and there is a recovery mode.

Nothing on this page makes a robot move. Physical motion is off until a person allows it, commissions the machine and arms it. See [safety.md](safety.md).

## Which computers

| Target | For | State |
|---|---|---|
| `arm64` image | Virtual machines with UEFI on ARM processors | Started and tested automatically, see [Test an image](#test-an-image) |
| `amd64` image | PCs with UEFI or BIOS, virtual machines | Started in an emulated PC, with UEFI and with BIOS, and with both ways of the first setup. Never on a real PC |
| `rpi` image | Raspberry Pi 5 and 4, 64 bit | Its system was started in a container, with the first setup and Studio. No Raspberry Pi was available, so its boot loader, kernel and hardware were never tried |
| Release archive | Ubuntu 24.04 on ARM64 or x86-64 | The same files as in the images |

A computer needs 2 GB of memory and 8 GB of disk. The idle system uses about 0.3 GB of memory.

## Install from an image

1. Check the download against its `.sha256` file: `shasum -a 256 -c yantrastack-*.img.xz.sha256`. That finds a damaged file. Whether it comes from the publisher shows the signature of the list of checksums, with OpenSSL 3 and the public key that the publisher has given you in another way:

   ```bash
   openssl pkeyutl -verify -pubin -inkey release-NAME.pub -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
   shasum -a 256 --ignore-missing -c SHA256SUMS
   ```

2. Write the image to a card or drive with a tool that shows you which one you are choosing, for example Raspberry Pi Imager ("Use custom image") or balenaEtcher. Everything on that card or drive is lost. YantraStack itself never writes to a disk for you.
3. Start the computer from it, in one of the two ways below.

**With a screen and a keyboard:** connect them and answer the questions. The same questions appear on every serial console, and the first complete set of answers counts.

**Without a screen:** the card has a small partition that every computer can open. Copy `yantra-setup.example.json` there to `yantra-setup.json` and write your own values into it. The file also works on a separate FAT-formatted USB stick, which is the only way on macOS for the `amd64` and `arm64` images.

```json
{
  "schema": "yantra.setup/v1",
  "name": "robot-1",
  "timezone": "Asia/Kolkata",
  "network": { "wifi": { "name": "Workshop", "password": "the Wi-Fi password", "country": "IN" } },
  "account": { "name": "asha", "password": "at least ten characters", "ssh_keys": ["ssh-ed25519 AAAA... asha@laptop"] },
  "reachable": true,
  "virtual_devices": true
}
```

| Field | Meaning |
|---|---|
| `name` | Name of the computer. Studio is then at `https://NAME.local` |
| `network` | Only for Wi-Fi or a fixed address. A cable needs no settings. `address` looks like `192.168.1.50/24`, with `gateway` and `dns` |
| `account` | One account for the computer, for SSH and for Studio. With `ssh_keys`, SSH accepts no passwords |
| `reachable` | `false` keeps Studio on this computer only |
| `virtual_devices` | Adds the simulated robots and boards |

The file holds a password, so it is overwritten and deleted after use. The chips of a card or stick can keep an older copy that normal programs cannot reach, so choose a password that you use nowhere else. If something in it is wrong, nothing is changed, and the reason is written next to it in `yantra-setup-error.txt`.

## Install on an existing Ubuntu 24.04

```bash
mkdir yantrastack && tar xzf yantrastack-*-linux-arm64.tar.gz -C yantrastack
sudo yantrastack/install.sh
```

It installs the Ubuntu packages it needs, puts the release into `/opt/yantrastack`, and asks the questions of the first setup. Add `--firewall` to close every port except SSH, Studio and the name service. `sudo yantrastack/install.sh --remove` takes everything away except the data.

## Open Studio

Open `https://NAME.local`, or the address that the computer shows above its login prompt. The connection is encrypted with a certificate that the computer made itself, so the browser warns the first time. Compare the SHA-256 fingerprint in the browser with the one on the screen of the computer, or with the output of:

```bash
openssl x509 -noout -fingerprint -sha256 -in /etc/yantrastack/tls.crt
```

The certificate is renewed by itself 30 days before it ends, at the next start.

## The command line

`yantra` works on the robot as it does on your own computer: `yantra status`, `yantra devices`, `yantra run examples/apps/pick-and-place --device sim-arm-01`. The data belongs to the user `yantra` of the services. The command runs as that user, for every account in the group `yantra`, and hands over copies of the files you name. What changes the computer itself, `yantra setup` and `yantra update FILE`, asks for your password.

`yantra new` and `yantra package build` work on your own files with your own signing keys in `~/.yantra`.

## Network

An image has a firewall. Open are port 22 (SSH), port 443 (Studio and the API), the name service, and ping. To open more, put a file into `/etc/nftables.d` and run `sudo systemctl restart nftables`:

```
# /etc/nftables.d/grpc.nft
tcp dport 50051 accept
```

gRPC is off. To turn it on, add `--grpc-port 50051` to `/etc/yantrastack/service.env` and run `sudo systemctl restart yantra-api`.

## Updates

An update is one signed file, `yantrastack-VERSION-TARGET.yup`. Install it in Studio under Settings, Updates, or with:

```bash
yantra update yantrastack-0.4.0-linux-arm64.yup
```

1. The signature is checked. Only keys in `/etc/yantrastack/keys/trusted` whose name starts with `release` may sign an update. An older version, a version for another processor, and a file that was changed are refused.
2. It is refused while a task runs or a robot is armed.
3. The new release is unpacked next to the one in use and tried out. Settings and history are saved.
4. The services stop, the release is switched in one step, and the services start.
5. The runtime, Studio, the API and the database must answer within two minutes. If they do not, the release before comes back together with the data from step 3.

If the power fails in between, the next start continues with step 5. The release before stays installed: go back with `yantra update rollback` or in Studio.

Studio cannot install anything itself. It leaves the file for a separate service that runs as root and checks everything again.

Security updates of Ubuntu itself are installed every day by `unattended-upgrades`, which never restarts the computer by itself.

## After a crash or a power cut

- The runtime reports to systemd from its main loop. If it hangs for 20 seconds, it is ended and started again.
- If the whole system hangs, the watchdog of the processor restarts it, on computers that have one, such as the Raspberry Pi.
- A task that was running is recorded as faulted. **It is never started again**, and no device is armed after a start.
- A file system that was damaged is repaired without asking.
- After three starts that ended before everything worked, the recovery menu opens. An orderly restart does not count.

## Recovery

The recovery menu runs on the screen and needs nothing of YantraStack except a shell. While it is open, neither the runtime nor Studio runs, so nothing can be moved from this computer. SSH works. It can show what went wrong, go back to the release before, restore a backup, reset the network, delete all data, and open a login.

There are three ways to open it:

- Choose "YantraStack recovery" in the start menu (PCs and virtual machines).
- Create an empty file called `yantra-recovery` on the small partition of the card. Its name may also end in `.txt`.
- It opens by itself after three failed starts.

## Services and files

| Service | Does |
|---|---|
| `yantra-boot` | Counts starts, decides about recovery, prepares a new computer |
| `yantra-setup` | The first setup, later only the certificate |
| `yantrad` | The runtime |
| `yantra-api` | API and Studio |
| `yantra-health` | Confirms that everything works after a start |
| `yantra-update` | Installs what was uploaded in Studio |
| `yantra-recovery` | The recovery menu |

See what they say with `journalctl -u yantrad` or `yantra logs`.

| Folder | Holds |
|---|---|
| `/opt/yantrastack/releases` | The releases, `current` and `previous` point to two of them |
| `/var/lib/yantrastack` | Everything that is yours: devices, tasks, applications, backups, history |
| `/etc/yantrastack` | Certificate, options of the API, trusted release keys |
| `/var/lib/yantrastack-system` | State of starts and updates |

## Build a release and an image

You need Ubuntu 24.04, or a Mac with Apple silicon, where `scripts/vm.sh` runs a small Ubuntu machine.

```bash
yantra package key release-mine                 # once. Keep ~/.yantra/keys/release-mine.pem safe
export YANTRA_RELEASE_KEY=release-mine
make package TARGET=linux-arm64                 # dist/yantrastack-VERSION-linux-arm64.tar.gz and .yup
make image TARGET=arm64                         # dist/yantrastack-VERSION-arm64.img.xz
```

The public part of the key goes into the release, so that computers installed from it accept your next update. Whoever has the private part can replace the software of all of them.

Every Python package is locked with its hash in [os/images/locks](../os/images/locks), and the Ubuntu images with theirs in [os/images/base.sums](../os/images/base.sums). Building an archive twice from the same commit gives the same archive. The Ubuntu packages in an image are the newest ones at the time of building, listed in the `.packages.txt` file next to it.

## Test an image

```bash
make test-image TARGET=arm64
```

This starts two virtual machines from the image in `dist/` and does what a person would do: the first setup from a file and by answering the questions, signing in from another computer, running applications in their sandbox, a power cut while a simulated robot drives, an update, an update that does not work, going back, and recovery. The result is in `build/test-results`. On Linux it needs `qemu-system-x86` and `ovmf`, or `qemu-system-arm` and `qemu-efi-aarch64`, and in both cases `dosfstools` and `mtools`. Of the two PCs, one starts with UEFI and the other one with the older BIOS.

For an image whose computer is not at hand, such as the one for the Raspberry Pi, there is a smaller test:

```bash
sudo apt install systemd-container xz-utils jq
sudo tests/image/container.sh dist/yantrastack-*-rpi.img.xz
```

It looks at the files on the card, starts the system of the image in a container, does the first setup from a file, and checks that the runtime and Studio answer and that no service failed. It needs Linux with a processor of the same kind; on a Mac with Apple silicon, `scripts/vm.sh run sudo tests/image/container.sh /mnt/src/dist/NAME` uses the small Ubuntu machine. The boot loader, the kernel and all hardware are left out, so it does not replace a start on the real computer.

## Limits

- No image was started on a real computer yet.
- The system is not split into two halves that are switched as a whole. Updates of YantraStack can be undone, updates of Ubuntu packages cannot.
- Applications are isolated with namespaces (bubblewrap), which is weaker than a virtual machine. Install only applications you trust with the permissions they ask for.
- Ubuntu's kernel is not a real-time kernel. Do not close control loops with hard deadlines on this computer; leave them to the controller of the machine.

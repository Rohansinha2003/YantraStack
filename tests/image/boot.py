"""Boots a finished system image in virtual machines and does what a person would do with it: the first setup from a file
and by answering the questions, work from another computer, updates, an update that does not work, recovery, a power cut.

    python tests/image/boot.py [arm64|amd64] [--only setup,wizard] [--keep]
    python tests/image/boot.py --only setup --from update      go on with the disk that --keep left, at one of the steps
    python tests/image/boot.py amd64 --until nothing_failed    only the steps up to this one, for slow emulation

It needs the image and the release from dist/, and the private key that signed the release (YANTRA_RELEASE_KEY). On a Mac
with Apple silicon it uses the program of scripts/vm.sh, elsewhere QEMU, with KVM if there is any. Without it a PC on an
ARM computer is imitated instruction by instruction, and gets ten times as long for everything. It writes only files,
never a disk.
"""

from __future__ import annotations

import argparse
import http.client
import io
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk/python"))

from yantrastack import __version__, updates  # noqa: E402

ON_MAC = sys.platform == "darwin"
WORK = ROOT / ".tools/vm/test"
MEMORY = os.environ.get("YANTRA_TEST_MEMORY", "2048")  # MB, for QEMU
NAME, USER, PASSWORD = "robot-7", "asha", "correct horse battery"
Json = dict[str, Any]


class Failed(Exception):
    """A check did not hold."""


def expect(holds: Any, why: str) -> None:
    if not holds:
        raise Failed(why)


class Box:
    """One virtual computer with a disk, perhaps a USB stick, a network and a serial console."""

    def __init__(self, label: str, target: str, disk: Path, number: int) -> None:
        self.label, self.target, self.disk, self.number = label, target, disk, number
        self.mac = f"5e:2a:11:0c:7e:{number + 0x10:02x}"
        self.stick: Path | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self.results: list[Json] = []
        self.console, self.lock = "", threading.Lock()
        self.cert = self.jar = self.address = ""
        self.patience = 1  # how many times longer than usual to wait

    # --- Power ---

    def start(self) -> None:
        disks = [str(self.disk), *([str(self.stick)] if self.stick else [])]
        if ON_MAC:
            argv = [str(ROOT / ".tools/vm/vm"), "--efi", str(self.disk.with_suffix(".efi")), "--mac", self.mac, "--memory", "1536", "--cpus", "4"]
            for disk in disks:
                argv += ["--disk", disk]
        else:
            machine = {"amd64": "x86_64", "arm64": "aarch64"}[self.target]
            native = os.uname().machine == machine and os.access("/dev/kvm", os.W_OK)
            self.patience = 1 if native else 10
            forward = ",".join(f"hostfwd=tcp:127.0.0.1:{self.at(port)[1]}-:{port}" for port in (22, 443))
            argv = [f"qemu-system-{machine}", "-m", MEMORY, "-smp", "4", "-nographic", "-netdev", f"user,id=n,{forward}", "-device", "virtio-net-pci,netdev=n",
                    *(["-enable-kvm", "-cpu", "host"] if native else ["-cpu", "max", "-accel", "tcg"])]
            if self.target == "arm64":
                argv += ["-machine", "virt", "-bios", "/usr/share/qemu-efi-aarch64/QEMU_EFI.fd"]
            elif self.label == "setup":  # PCs start in two ways, and each of the two machines tries one: UEFI here, BIOS there
                argv += ["-bios", "/usr/share/ovmf/OVMF.fd"]
            for disk in disks:
                argv += ["-drive", f"file={disk},format=raw,if=virtio,cache=writeback"]
        self.console = ""
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        threading.Thread(target=self._listen, args=(self.process,), daemon=True).start()

    def _listen(self, process: subprocess.Popen[bytes]) -> None:
        assert process.stdout
        with (WORK / f"{self.label}.console.txt").open("ab") as log:
            while data := os.read(process.stdout.fileno(), 65536):
                log.write(data)
                log.flush()
                with self.lock:
                    self.console += re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", data.decode(errors="replace"))

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def cut_power(self) -> None:
        if self.process:
            self.process.kill()
            self.process.wait()
        if ON_MAC:  # the system's virtualization service lets go of the files a moment later, and refuses a new start until then
            until = time.monotonic() + 30
            while subprocess.run(["lsof", "-t", str(self.disk), str(self.disk.with_suffix(".efi"))], capture_output=True).stdout and time.monotonic() < until:
                time.sleep(0.05)

    def shut_down(self) -> None:
        """The way a person does it."""
        self.root("systemctl poweroff", check=False)
        assert self.process
        self.process.wait(90 * self.patience)

    # --- Console ---

    def wait_for(self, text: str, seconds: float = 180) -> None:
        """Wait for something on the console, and forget what came before it."""
        until = time.monotonic() + seconds * self.patience
        while time.monotonic() < until:
            with self.lock:
                if (at := self.console.find(text)) >= 0:
                    self.console = self.console[at + len(text):]
                    return
            if not self.running():
                raise Failed(f"The machine stopped while waiting for {text!r}")
            time.sleep(0.05)
        raise Failed(f"The console did not show {text!r} within {seconds:.0f} s. It ended with:\n{self.console[-1500:]}")

    def type(self, text: str) -> None:
        assert self.process and self.process.stdin
        time.sleep(0.2)
        self.process.stdin.write(f"{text}\r".encode())
        self.process.stdin.flush()

    # --- Network ---

    def at(self, port: int) -> tuple[str, int]:
        if not ON_MAC:
            return "127.0.0.1", port + 20000 + self.number * 1000
        if not self.address:
            plain = ":".join(f"{int(part, 16):x}" for part in self.mac.split(":"))  # macOS leaves leading zeros out
            leases = [(int(lease, 16), address) for address, hardware, lease in
                      re.findall(r"ip_address=(\S+)\s+hw_address=1,(\S+)\s+identifier=\S+\s+lease=(\S+)", Path("/var/db/dhcpd_leases").read_text()) if hardware == plain]
            shown = re.search(r"https://(\d+\.\d+\.\d+\.\d+)", self.console)
            if not leases and not shown:
                raise ConnectionError("no address yet")
            self.address = shown[1] if shown else max(leases)[1]
        return self.address, port

    def ssh(self, command: str, *, given: str | None = None, check: bool = True, seconds: float = 120, options: tuple[str, ...] = ()) -> str:
        host, port = self.at(22)
        done = subprocess.run(["ssh", "-q", "-i", str(WORK / "key"), "-p", str(port), "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                               "-o", f"ConnectTimeout={5 * self.patience}", "-o", "BatchMode=yes", *options, f"{USER}@{host}", command], input=given, capture_output=True, text=True, timeout=seconds * self.patience)
        if check and done.returncode:
            raise Failed(f"{command!r} ended with {done.returncode}: {(done.stderr + done.stdout).strip()[-600:]}")
        return done.stdout.strip()

    def root(self, command: str, *, check: bool = True, seconds: float = 120) -> str:
        return self.ssh(f"sudo -S -p '' bash -c {_quoted(command)}", given=PASSWORD + "\n", check=check, seconds=seconds)

    def copy_in(self, path: Path) -> None:
        host, port = self.at(22)
        subprocess.run(["scp", "-q", "-i", str(WORK / "key"), "-P", str(port), "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", str(path), f"{USER}@{host}:"],
                       check=True, timeout=120 * self.patience)

    def wait_until(self, test: Callable[[], Any], what: str, seconds: float = 180) -> Any:
        until, why = time.monotonic() + seconds * self.patience, ""
        while time.monotonic() < until:
            try:
                if found := test():
                    return found
            except (OSError, Failed, subprocess.SubprocessError, http.client.HTTPException, ValueError) as exc:
                why = str(exc)
            expect(self.running(), f"The machine stopped while waiting for {what}")
            time.sleep(0.5)
        raise Failed(f"No {what} within {seconds:.0f} s. {why}\nThe console ended with:\n{self.console[-1500:]}")

    def http(self, method: str, path: str, body: Any = None, raw: bytes | None = None, name: str = f"{NAME}.local", fresh: bool = False) -> Any:
        """Speak to Studio's API like a browser that trusts exactly this computer's certificate."""
        if fresh or not self.cert:
            self.cert = self.ssh("cat /etc/yantrastack/tls.crt")
        context = ssl.create_default_context(cadata=self.cert)
        plain = socket.create_connection(self.at(443), timeout=60 * self.patience)
        connection = http.client.HTTPSConnection(name, timeout=60 * self.patience)
        connection.sock = context.wrap_socket(plain, server_hostname=name)
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        headers = {"Host": name, "Origin": f"https://{name}", "Content-Type": "application/octet-stream" if raw is not None else "application/json", **({"Cookie": self.jar} if self.jar else {})}
        try:
            connection.request(method, path, data, headers)
            answer = connection.getresponse()
            text = answer.read()
            if cookie := answer.getheader("Set-Cookie"):
                self.jar = cookie.split(";")[0]
            if answer.status >= 400:
                raise Failed(f"{method} {path}: {answer.status} {text[:400].decode(errors='replace')}")
            return json.loads(text) if "json" in (answer.getheader("Content-Type") or "") else text
        finally:
            connection.close()

    def healthy(self) -> bool:
        return bool(self.http("GET", "/healthz")["ok"])

    def sign_in(self) -> None:
        self.http("POST", "/api/v1/auth/login", {"name": USER, "password": PASSWORD})

    # --- Report ---

    def do(self, step: Step, releases: dict[str, Path]) -> None:
        facts: Json = {}
        began, text = time.monotonic(), step.__doc__ or step.__name__
        try:
            step(self, releases, facts)
        except Exception as exc:
            self.results.append({"step": text, "ok": False, "error": str(exc)})
            print(f"  FAIL  {self.label}: {text}\n        {exc}", flush=True)
            raise
        self.results.append({"step": text, "ok": True, "seconds": round(time.monotonic() - began, 1), **facts})
        print(f"  ok    {self.label}: {text}  {time.monotonic() - began:.1f} s{''.join(f', {k} {v}' for k, v in facts.items())}", flush=True)


def _quoted(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


# --- Other releases, made from the finished one ---

def variant(archive: Path, version: str, key: str, target: str, broken: bool = False) -> Path:
    """The same release under another number, without compiling it again. The broken one damages the settings and has an
    API that ends at once, so that only the check after the start can notice."""
    old, new, out = __version__.encode(), version.encode(), io.BytesIO()
    assert len(old) == len(new)
    with tarfile.open(archive) as source, tarfile.open(fileobj=out, mode="w:gz", compresslevel=1) as result:
        for member in source:
            data = source.extractfile(member).read()  # type: ignore[union-attr]
            if member.name == "bin/yantrad":
                expect(old in data, "The version was not found in yantrad")
                data = data.replace(old, new)
            elif member.name == "VERSION":
                data = new + b"\n"
            elif member.name.startswith("wheels/yantrastack-"):
                wheel = io.BytesIO()
                with zipfile.ZipFile(io.BytesIO(data)) as a, zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as b:
                    for item in a.infolist():
                        content = a.read(item)
                        if item.filename == "yantrastack/__init__.py":
                            content = content.replace(old, new)
                        if broken and item.filename == "yantra_api/__main__.py":
                            content = b"import os, pathlib\n(pathlib.Path(os.environ['YANTRA_HOME']) / 'config.json').write_text('{\"schema\": \"yantra.config/v1\", \"limits.queue\": 3}')\nraise SystemExit('Broken on purpose')\n"
                        b.writestr(item, content)
                data = wheel.getvalue()
            member.size = len(data)
            result.addfile(member, io.BytesIO(data))
    path = WORK / f"yantrastack-{version}.yup"
    unsigned = WORK / f"{version}.tar.gz"
    unsigned.write_bytes(out.getvalue())
    updates.pack(unsigned, version, path, key, target=target, python="3.12")
    unsigned.unlink()
    return path


def stick_with(name: str, text: str) -> Path:
    folder, image = WORK / "stick", WORK / "stick.cdr"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(text)
    image.unlink(missing_ok=True)
    if ON_MAC:
        subprocess.run(["hdiutil", "create", "-quiet", "-srcfolder", str(folder), "-fs", "MS-DOS", "-volname", "YANTRA", "-layout", "NONE", "-format", "UDTO", "-o", str(image.with_suffix(""))], check=True)
    else:
        subprocess.run(["mkfs.vfat", "-n", "YANTRA", "-C", str(image), "40960"], check=True, capture_output=True)
        subprocess.run(["mcopy", "-i", str(image), str(folder / name), "::"], check=True)
    (folder / name).unlink()
    return image


# --- What is checked ---

def from_a_stick(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """The first setup, from a file on a USB stick"""
    key = (WORK / "key.pub").read_text().strip()
    plan = {"schema": "yantra.setup/v1", "name": NAME, "timezone": "Asia/Kolkata", "account": {"name": USER, "password": PASSWORD, "ssh_keys": [key]}, "reachable": True, "virtual_devices": True}
    box.stick = stick_with("yantra-setup.json", json.dumps(plan))
    box.start()
    box.wait_until(lambda: box.ssh("true") == "", "account to log in with", 300)
    box.wait_until(box.healthy, "answer from Studio", 120)
    expect(box.ssh("hostname; timedatectl show -p Timezone --value").split("\n") == [NAME, "Asia/Kolkata"], "The name or the time zone is wrong")
    expect({"sudo", "yantra"} <= set(box.ssh("id -nG").split()), "The account is not in the right groups")
    facts["disk"] = box.ssh("df --output=size -h / | tail -1").strip()
    expect(float(facts["disk"].rstrip("G")) > 6, f"The file system did not grow: {facts['disk']}")


def nothing_failed(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Nothing failed, and the file with the password is gone"""
    box.wait_until(lambda: box.ssh("systemctl is-system-running", check=False) in ("running", "degraded"), "end of the start", 120)
    expect(not box.ssh("systemctl --failed --no-legend --plain"), "Services failed: " + box.ssh("systemctl --failed --no-legend --plain"))
    box.ssh("sync")
    expect(PASSWORD.encode() not in box.stick.read_bytes(), "The password is still on the stick")
    checks = json.loads(box.ssh("yantra --json doctor"))
    bad = [c["message"] for c in checks if c["result"] == "fail"]
    expect(not bad, f"Doctor: {bad}")
    facts["notes"] = "; ".join(c["message"] for c in checks if c["result"] == "warn") or "none"
    facts["start"] = re.sub(r"^Startup finished in |\s*\n.*", "", box.ssh("systemd-analyze"), flags=re.S)
    facts["memory"] = box.ssh("free -m | awk '/^Mem/ {print $3 \" MB in use\"}'")


def another_computer(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Another computer finds it by its name, checks the certificate and signs in"""
    if ON_MAC:
        began, address = time.monotonic(), box.at(22)[0]
        box.wait_until(lambda: socket.gethostbyname(f"{NAME}.local") == address, f"computer named {NAME}.local at {address}", 30)
        facts["name"] = f"found after {time.monotonic() - began:.1f} s"
    box.sign_in()
    devices = box.http("GET", "/api/v1/devices")
    devices = devices["items"] if isinstance(devices, dict) else devices
    expect(len(devices) == 8 and all(d["simulated"] for d in devices), f"Expected the 8 simulated devices, got {[d['id'] for d in devices]}")
    expect(b"<html" in box.http("GET", "/").lower(), "Studio is missing")
    host = box.at(22)[0]
    if ON_MAC:
        for port, wanted in ((22, True), (443, True), (111, False), (8787, False), (50051, False)):
            with socket.socket() as s:
                s.settimeout(1)
                expect((s.connect_ex((host, port)) == 0) is wanted, f"Port {port} should be {'open' if wanted else 'closed'}")
    said = box.ssh("true", check=False, options=("-o", "PubkeyAuthentication=no", "-v"))
    expect("password" not in box.root("sshd -T | grep -i '^passwordauthentication yes'", check=False), f"SSH accepts passwords although there is a key {said}")


def applications(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Applications run in their sandbox, also one from a person's own folder"""
    box.ssh("yantra run examples/apps/pick-and-place --device sim-arm-01", seconds=180)
    box.ssh("yantra new app my-app && yantra run my-app --device uno-1", seconds=60)
    box.ssh("yantra doctor --report report.zip >/dev/null && test -s report.zip && test -O report.zip")
    spy = "print(__import__('subprocess').run(['ls', '/home', '/etc/yantrastack'], capture_output=True))"
    box.ssh(f"cat > my-app/main.py <<'PY'\nimport pathlib\nfor place in ('/etc/passwd', '/home', '/var/lib/yantrastack/journal.db', '/etc/yantrastack/tls.key'):\n    try:\n        p = pathlib.Path(place); list(p.iterdir()) if p.is_dir() else p.read_bytes(); print('OPEN', place)\n    except OSError as e:\n        print('closed', place)\ntry:\n    {spy}\n    print('OPEN shell')\nexcept OSError:\n    print('closed shell')\nPY")
    said = box.ssh("grep -l main.py my-app/yantra.yaml >/dev/null && yantra run my-app --device uno-1", seconds=60)
    expect("OPEN" not in said and said.count("closed") >= 4, f"The sandbox let something through: {said}")


def rights(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """The services may restart the runtime and nothing else"""
    box.root("runuser -u yantra -- systemctl restart yantrad.service")
    said = box.root("runuser -u yantra -- systemctl restart ssh.service 2>&1; echo $?", check=False)
    expect(not said.endswith("0") or "denied" in said or "authentication" in said.lower(), f"The services could restart SSH: {said}")
    box.wait_until(box.healthy, "answer after the restart", 60)


def power_cut(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """A power cut while a robot drives: the task is not repeated"""
    box.ssh("yantra tasks run sim-rover-01 base.navigate_to destination=station_c >/dev/null 2>&1 & sleep 0.1", check=False)
    box.wait_until(lambda: [t for t in json.loads(box.ssh("yantra --json tasks list --active")) if t["state"] == "running"], "running task", 30)
    time.sleep(1)
    box.cut_power()
    box.start()
    box.wait_until(box.healthy, "answer from Studio", 240)
    last = json.loads(box.ssh("yantra --json tasks list --limit 1"))[0]
    expect(last["state"] == "faulted" and last["error"]["code"] == "RUNTIME_RESTARTED", f"The task is {last['state']}: {last.get('error')}")
    expect(not json.loads(box.ssh("yantra --json tasks list --active")), "Something runs after the power cut")
    facts["message"] = last["error"]["message"]


def update(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """An update from the command line, checked after the restart"""
    box.copy_in(releases["good"])
    box.root(f"yantra update /home/{USER}/{releases['good'].name}", seconds=400)
    box.wait_until(box.healthy, "answer from Studio", 60)
    box.sign_in()
    now = box.http("GET", "/api/v1/system/updates")
    expect(now["version"] == releases["good"].stem.split("-")[1] and now["previous"] == __version__ and now["last"]["ok"], f"After the update: {now}")
    expect(len(json.loads(box.ssh("yantra --json tasks list"))) >= 2, "The history is gone")


def broken_update(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """An update that does not work, from Studio: the release and the data before it come back"""
    settings = box.root("cat /var/lib/yantrastack/config.json")
    box.http("POST", "/api/v1/system/updates", raw=releases["broken"].read_bytes())
    def undone() -> Any:
        found = box.root("cat /var/lib/yantrastack-system/update.json; ls /var/lib/yantrastack-system")
        return json.loads(found.split("\n")[0]) if "installing" not in found and releases["broken"].stem.split("-")[1] in found else None
    last = box.wait_until(undone, "result of the update", 420)
    expect(last["ok"] is False and last["now"] == releases["good"].stem.split("-")[1], f"After the broken update: {last}")
    facts["reason"] = last["error"]
    box.wait_until(box.healthy, "answer from Studio", 90)
    expect(box.root("cat /var/lib/yantrastack/config.json") == settings, "The settings were not restored")
    expect(not box.ssh("systemctl --failed --no-legend --plain | grep -v yantra-update", check=False), "Services failed: " + box.ssh("systemctl --failed --no-legend --plain"))


def back(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Back to the release before, from Studio"""
    box.sign_in()
    box.http("POST", "/api/v1/system/updates/rollback")
    box.wait_until(lambda: box.healthy() and box.ssh("yantra version").startswith(f"yantra {__version__}"), "release before", 200)
    box.wait_until(lambda: "installing" not in box.ssh("ls /var/lib/yantrastack-system"), "end of the change", 60)


def interrupted_update(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Two power cuts during updates: before the change the old release goes on, after it the new one is checked first"""
    new = releases["good"].stem.split("-")[1]
    for moment, wanted, waiting in (("unpacking", __version__, f"test -e /var/lib/yantrastack-system/installing && ! test -e /opt/yantrastack/previous && test -d /opt/yantrastack/releases/{new}/python/bin"),
                                    ("just changed", new, f'[ "$(readlink /opt/yantrastack/current)" = releases/{new} ]')):
        box.http("POST", "/api/v1/system/updates", raw=releases["good"].read_bytes())
        box.root(f"timeout 120 sh -c 'until {waiting}; do sleep 0.05; done' && {{ test {moment == 'unpacking':d} = 1 || sync; }}")
        box.cut_power()
        box.start()
        box.wait_until(box.healthy, "answer from Studio", 240)
        box.wait_until(lambda: "pending" not in box.ssh("ls /var/lib/yantrastack-system"), "confirmed release", 120)
        box.sign_in()
        now = box.http("GET", "/api/v1/system/updates")
        expect(now["version"] == wanted and not now["working"], f"After a power cut while it was {moment}: {now}")
        expect(now["last"]["ok"] is (wanted == new) and (wanted == new or "switched off" in now["last"]["error"]), f"What Studio says: {now['last']}")
        status = json.loads(box.ssh("yantra --json status"))
        expect(status["version"] == wanted and not status["tasks"]["active"] and not status["safety"]["physical_motion_allowed"], f"The runtime says: {status['version']}, {status['tasks']}, {status['safety']}")
        nothing = box.ssh("systemctl --failed --no-legend --plain", check=False)
        expect(not nothing, f"Services failed after a power cut while it was {moment}: {nothing}")


def recovery(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Recovery: a file on the boot partition opens the menu, and nothing can move"""
    box.root("touch /boot/efi/yantra-recovery")
    box.root("systemctl reboot", check=False)
    box.wait_for("YantraStack recovery on", 180)
    box.wait_for("Number:", 20)
    box.wait_until(lambda: box.ssh("systemctl is-active yantrad yantra-api", check=False) == "inactive\ninactive", "login over the network", 60)
    box.type("1")
    box.wait_for("Services with problems:", 30)
    box.wait_for("Press Enter", 30)
    box.type("")
    box.wait_for("Number:", 20)
    box.type("7")
    box.wait_until(lambda: box.healthy() and box.ssh("test -e /run/yantra-recovery || echo normal") == "normal", "normal start", 240)
    expect(box.ssh("cat /var/lib/yantrastack-system/starts") == "0" or box.wait_until(lambda: box.ssh("cat /var/lib/yantrastack-system/starts") == "0", "confirmed start", 60), "The start was not confirmed")


def shut_down(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """It shuts down in order"""
    box.shut_down()


def by_answering(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """The first setup, by answering on the console"""
    box.start()
    box.wait_for("Name of this computer", 300)
    box.type("Not A Name")
    box.wait_for("Name of this computer", 20)
    box.type("bench-2")
    box.wait_for("Time zone", 20)
    box.type("Europe/Berlin")
    box.wait_for("Your user name", 20)
    box.type(USER)
    box.wait_for("Password, at least 10 characters:", 20)
    box.type("short")
    box.wait_for("Password, at least 10 characters:", 20)
    box.type(PASSWORD)
    box.wait_for("The same password again:", 20)
    box.type(PASSWORD)
    box.wait_for("May other computers", 20)
    box.type("no")
    box.wait_for("Add the simulated robots", 20)
    box.type("yes")
    box.wait_for("Ready. Open https://localhost", 180)


def console_login(box: Box, releases: dict[str, Path], facts: Json) -> None:
    """Log in on the console and use the command line"""
    box.wait_for("bench-2 login:", 90)
    box.type(USER)
    box.wait_for("Password:", 20)
    box.type(PASSWORD)
    box.wait_for("$", 30)
    box.type("until curl -s --cacert /etc/yantrastack/tls.crt https://localhost/healthz; do sleep 1; done")
    box.wait_for('"ok":true', 90)
    box.type("yantra tasks run sim-arm-01 arm.home; echo result $?")
    box.wait_for("result 0", 60)
    if ON_MAC:
        with socket.socket() as s:
            s.settimeout(2)
            box.type("hostname -I")
            time.sleep(1)
            address = re.search(r"\d+\.\d+\.\d+\.\d+", box.console)
            expect(address and s.connect_ex((address[0], 443)) != 0, "Studio is open to the network although nobody wanted that")
    box.type("sudo systemctl poweroff")
    box.wait_for("password", 20)
    box.type(PASSWORD)
    assert box.process
    box.process.wait(90 * box.patience)


Step = Callable[[Box, dict[str, Path], Json], None]
FLOWS: dict[str, list[Step]] = {"setup": [from_a_stick, nothing_failed, another_computer, applications, rights, power_cut, update, broken_update, back, interrupted_update, recovery, shut_down], "wizard": [by_answering, console_login]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", nargs="?", default="arm64" if ON_MAC else "amd64", choices=["arm64", "amd64"])
    parser.add_argument("--only", default=",".join(FLOWS))
    parser.add_argument("--keep", action="store_true", help="keep the disks afterwards")
    parser.add_argument("--from", dest="begin", default="", help="the step to go on with, after --keep")
    parser.add_argument("--until", default="", help="the last step")
    a = parser.parse_args()
    if ON_MAC and a.target != "arm64":
        print("On a Mac this starts only the image for ARM processors. Test the one for PCs on Linux, with QEMU.", file=sys.stderr)
        return 2
    key = os.environ.get("YANTRA_RELEASE_KEY", "")
    image, archive = ROOT / f"dist/yantrastack-{__version__}-{a.target}.img.xz", ROOT / f"dist/yantrastack-{__version__}-linux-{'arm64' if a.target == 'arm64' else 'x86_64'}.tar.gz"
    if not image.exists() or not archive.exists() or not key:
        print(f"Build them first, with YANTRA_RELEASE_KEY set: scripts/package.sh linux-{'arm64' if a.target == 'arm64' else 'x86_64'}; scripts/image.sh {a.target}", file=sys.stderr)
        return 2
    if ON_MAC:
        subprocess.run([str(ROOT / "scripts/vm.sh"), "program"], check=True)
    major, minor, patch = __version__.split(".")
    versions = {"good": f"{major}.{minor}.{int(patch) + 1}", "broken": f"{major}.{minor}.{int(patch) + 2}"}
    releases = {name: WORK / f"yantrastack-{version}.yup" for name, version in versions.items()}
    base = WORK / "base.img"
    if not a.begin:
        print("Unpacking", flush=True)
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(WORK / "key")], check=True)
        with base.open("wb") as f:
            subprocess.run(["xz", "-dc", "-T0", str(image)], stdout=f, check=True)
        os.truncate(base, 8 << 30)  # a larger disk than the image, which the first start must use
        if "setup" in a.only:
            for name, version in versions.items():
                variant(archive, version, key, "linux-arm64" if a.target == "arm64" else "linux-x86_64", broken=name == "broken")
    boxes, threads, failed = [], [], []

    def run(box: Box, steps: list[Step]) -> None:
        try:
            if a.begin:
                steps = steps[[s.__name__ for s in steps].index(a.begin):]
                box.start()
                box.wait_until(box.healthy, "answer from Studio", 240)
                box.sign_in()
            for step in steps:
                box.do(step, releases)
                if step.__name__ == a.until:
                    break
        except Exception as exc:
            failed.append(f"{box.label}: {type(exc).__name__}")
            if not box.results or box.results[-1]["ok"]:
                print(f"  FAIL  {box.label}: {type(exc).__name__}: {exc}", flush=True)
        finally:
            if not (a.keep and failed):
                box.cut_power()

    for number, name in enumerate(a.only.split(",")):
        disk = WORK / f"{name}.img"
        if not a.begin:
            subprocess.run(["cp", *(["-c"] if ON_MAC else ["--reflink=auto", "--sparse=always"]), str(base), str(disk)], check=True)
        boxes.append(Box(name, a.target, disk, number))
        threads.append(threading.Thread(target=run, args=(boxes[-1], FLOWS[name])))
    base.unlink(missing_ok=True)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    report = ROOT / f"build/test-results/image-{a.target}.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"image": image.name, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": {b.label: b.results for b in boxes}}, indent=2) + "\n")
    print(f"{'FAILED: ' + ', '.join(failed) if failed else 'Everything worked'}. Details: {report.relative_to(ROOT)}, consoles: {WORK.relative_to(ROOT)}/*.console.txt")
    if not a.keep and not failed:
        for disk in WORK.glob("*.img"):
            disk.unlink()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

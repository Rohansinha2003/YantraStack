"""YantraStack as part of an operating system: the first setup of a computer, the check after a start, and updates
that undo themselves.

This is for installations made with install.sh on Linux with systemd. The parts that must work even when a release
does not are in os/recovery/guard and os/recovery/recovery, which need only a shell.
"""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import getpass
import http.client
import ipaddress
import json
import os
import pwd
import select
import shutil
import signal
import ssl
import subprocess
import sys
import termios
import time
import zoneinfo
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import __version__, schema, updates
from .client import Runtime, home_dir
from .errors import YantraError
from .paths import root

HOME, SETTINGS, STATE = Path("/var/lib/yantrastack"), Path("/etc/yantrastack"), Path("/var/lib/yantrastack-system")
BOOT = (Path("/boot/firmware"), Path("/boot/efi"))
ISSUE = Path("/etc/issue.d/yantrastack.issue")
EVERYWHERE = "0.0.0.0"  # noqa: S104 - only together with a certificate, which the API insists on
SERVICES = ("yantra-api.service", "yantrad.service")
REQUEST = Path("updates/request.json")  # below HOME: what the API asks the updater to do
GIVES_UP_AFTER = 4  # starts of the same service
CERTIFICATE_DAYS = 800  # browsers refuse certificates that are valid for longer than 825
Json = dict[str, Any]


def managed() -> bool:
    """Whether systemd runs the services of this installation."""
    return sys.platform == "linux" and SETTINGS.is_dir() and home_dir() == HOME and Path("/run/systemd/system").is_dir()


def recovering() -> bool:
    return Path("/run/yantra-recovery").exists()


def need_root() -> None:
    if os.geteuid() != 0:
        raise YantraError("NOT_ALLOWED", "This changes the computer itself. Run it with sudo.")


def run(*argv: str | Path, given: str | None = None, check: bool = True, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(list(map(str, argv)), input=given, capture_output=True, text=True, timeout=300, env={**os.environ, **(env or {})})
    if check and done.returncode:
        raise YantraError("SETUP_FAILED", f"{Path(argv[0]).name} did not work: {(done.stderr or done.stdout).strip()[-300:]}")
    return done.stdout


def as_service(*argv: str, secret: str = "") -> str:
    """Run the command line as the user of the services, so that every file belongs to them."""
    # A password goes into the environment and not on the command line, where every user could read it.
    return run("runuser", "-u", "yantra", "--", root() / "python/bin/yantra", *argv, env={"YANTRA_HOME": str(HOME), "YANTRA_PASSWORD": secret})


def write(path: Path, text: str, mode: int = 0o644, owner: str = "root") -> None:
    """Replace a file in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_CREAT | os.O_WRONLY | os.O_EXCL, mode), "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    new.chmod(mode)
    if os.geteuid() == 0:
        user = pwd.getpwnam(owner)
        os.chown(new, user.pw_uid, user.pw_gid)
    new.replace(path)


# --- First setup ---

def check_plan(plan: Any) -> list[str]:
    """Everything wrong with a setup file, before anything is changed."""
    bad = schema.problems("setup", plan)
    if bad:
        return bad
    if plan.get("timezone", "UTC") not in zoneinfo.available_timezones():
        bad.append(f"timezone is not known: {plan['timezone']}")
    if plan["account"]["name"] in ("root", "yantra", "admin-group") or _reserved(plan["account"]["name"]):
        bad.append(f"account.name {plan['account']['name']} is used by the system")
    net = plan.get("network", {})
    try:
        if "address" in net:
            here = ipaddress.ip_interface(net["address"])
            if "gateway" in net and ipaddress.ip_address(net["gateway"]) not in here.network:
                bad.append("network.gateway is not in the same network as network.address")
        elif "gateway" in net:
            bad.append("network.gateway needs network.address")
    except ValueError as exc:
        bad.append(f"network: {exc}")
    return bad


def _reserved(name: str) -> bool:
    try:
        return pwd.getpwnam(name).pw_uid < 1000
    except KeyError:
        return False


def netplan(network: Json) -> str:
    """Settings for Ubuntu's network service. JSON is valid YAML, so nothing can be quoted wrongly."""
    out: Json = {"version": 2}
    # Known to the router by the hardware address, so that an address can be reserved before the first start.
    automatic = {"dhcp-identifier": "mac", "optional": True}
    cable: Json = {"match": {"name": "e*"}, "dhcp4": "address" not in network, **automatic}
    if "address" in network:
        cable |= {"addresses": [network["address"]]}
        if "gateway" in network:
            cable["routes"] = [{"to": "default", "via": network["gateway"]}]
        if "dns" in network:
            cable["nameservers"] = {"addresses": network["dns"]}
    out["ethernets"] = {"cable": cable}
    if wifi := network.get("wifi"):
        out["wifis"] = {"wlan0": {"dhcp4": True, **automatic, "regulatory-domain": wifi["country"], "access-points": {wifi["name"]: {"password": wifi["password"]}}}}
    return json.dumps({"network": out}, indent=2) + "\n"


def certificate(name: str, force: bool = False) -> bool:
    """A certificate for this computer's names. Returns whether a new one was made."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID

    crt, key = SETTINGS / "tls.crt", SETTINGS / "tls.key"
    names = [name, f"{name}.local", "localhost"]
    now = datetime.datetime.now(datetime.UTC)
    if crt.exists() and key.exists() and not force:
        old = x509.load_pem_x509_certificate(crt.read_bytes())
        same = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        # A computer without a battery-backed clock can start in the past, which is no reason for a new certificate.
        if same == names and old.not_valid_after_utc - now > datetime.timedelta(days=30):
            return False
    secret = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, f"{name}.local"), x509.NameAttribute(x509.NameOID.ORGANIZATION_NAME, "YantraStack on this computer")])
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(secret.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=CERTIFICATE_DAYS))
            .add_extension(x509.SubjectAlternativeName([*map(x509.DNSName, names), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False).sign(secret, hashes.SHA256()))
    write(key, secret.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(), 0o600, "yantra")
    write(crt, made.public_bytes(serialization.Encoding.PEM).decode())
    return True


def fingerprint() -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    return x509.load_pem_x509_certificate((SETTINGS / "tls.crt").read_bytes()).fingerprint(hashes.SHA256()).hex(":").upper()


def greeting(name: str, reachable: bool) -> str:
    """What the console shows above its login prompt. The program that prints it fills in \\4, the address."""
    if not reachable:
        return f"YantraStack {__version__} on {name}\nStudio: https://localhost, on this computer only\n\n"
    mark = fingerprint()
    return f"YantraStack {__version__} on {name}\nStudio: https://{name}.local or https://\\4\nIts certificate, SHA-256:\n  {mark[:47]}\n  {mark[48:]}\n\n"


def set_up(plan: Json, say: Callable[[str], None] = print) -> None:
    """Give this computer its name, network, account and certificate, and start the services."""
    need_root()
    if bad := check_plan(plan):
        raise YantraError("INVALID_SETUP", f"The setup is not usable: {'; '.join(bad)}.")
    name, account, reachable = plan["name"], plan["account"], plan.get("reachable", True)

    say(f"Name: {name}")
    run("hostnamectl", "hostname", name)
    hosts = [line for line in Path("/etc/hosts").read_text().splitlines() if not line.startswith("127.0.1.1")]
    write(Path("/etc/hosts"), "\n".join([*hosts, f"127.0.1.1 {name}"]) + "\n")
    if "timezone" in plan:
        run("timedatectl", "set-timezone", plan["timezone"])
        write(Path("/etc/timezone"), plan["timezone"] + "\n")  # older programs look here

    if network := plan.get("network"):
        say("Network: " + ", ".join(filter(None, [f"Wi-Fi {network['wifi']['name']}" if "wifi" in network else "", network.get("address", "")])))
        write(Path("/etc/netplan/60-yantrastack.yaml"), netplan(network), 0o600)
        run("netplan", "generate")
        run("netplan", "apply")

    say(f"Account: {account['name']}")
    try:
        pwd.getpwnam(account["name"])
        run("usermod", "--append", "--groups", "sudo,yantra", account["name"])
    except KeyError:
        run("useradd", "--create-home", "--shell", "/bin/bash", "--groups", "sudo,yantra", account["name"])
    run("chpasswd", given=f"{account['name']}:{account['password']}\n")
    keys = account.get("ssh_keys", [])
    if keys:
        user = pwd.getpwnam(account["name"])
        folder = Path(user.pw_dir) / ".ssh"
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chown(folder, user.pw_uid, user.pw_gid)
        write(folder / "authorized_keys", "\n".join(keys) + "\n", 0o600, account["name"])
    # With a key nobody needs to be able to guess a password over the network.
    write(Path("/etc/ssh/sshd_config.d/10-yantrastack.conf"), f"PermitRootLogin no\nPasswordAuthentication {'no' if keys else 'yes'}\n")
    run("systemctl", "try-reload-or-restart", "ssh.service", check=False)

    say("Certificate and Studio")
    certificate(name)
    where = f"--host {EVERYWHERE if reachable else '127.0.0.1'} --port 443 --tls-cert {SETTINGS}/tls.crt --tls-key {SETTINGS}/tls.key"
    write(ISSUE, greeting(name, reachable))
    run("systemctl", "try-restart", "avahi-daemon.service", check=False)  # it announces the name
    as_service("init", *([] if plan.get("virtual_devices", True) else ["--no-virtual"]))
    if account["name"] not in as_service("--json", "users", "list"):
        as_service("users", "add", account["name"], "--role", "admin", secret=account["password"])
    write(SETTINGS / "service.env", f"# Written by the setup. Change it and run: sudo systemctl restart yantra-api\nYANTRA_API_OPTIONS=\"{where} --allow-host {name} --allow-host {name}.local\"\n")
    run("systemctl", "enable", "--quiet", "yantrad.service", "yantra-api.service", "yantra-health.service")
    if not recovering():
        run("systemctl", "restart", "yantrad.service")
        run("systemctl", "restart", "--no-block", "yantra-api.service", "yantra-health.service")
    say(f"Ready. Open https://{name}.local" if reachable else "Ready. Open https://localhost on this computer")
    if reachable:
        say(f"The browser will not know the certificate. Compare its SHA-256 fingerprint: {fingerprint()}")


def ask() -> Json:
    """The questions on the console."""
    def question(text: str, default: str = "", check: Callable[[str], str | None] = lambda _: None) -> str:
        while True:
            answer = input(f"{text}{f' [{default}]' if default else ''}: ").strip() or default
            if not (problem := check(answer)):
                return answer
            print(f"  {problem}")

    def yes(text: str, default: bool = True) -> bool:
        return question(f"{text} (yes/no)", "yes" if default else "no", lambda a: None if a in ("yes", "no") else "Please answer yes or no") == "yes"

    def part(**changed: Any) -> str | None:
        """Checks one answer with the rules for the whole file."""
        sample: Json = {"schema": "yantra.setup/v1", "name": "x", "account": {"name": "someone", "password": "long enough"}} | changed
        found = check_plan(sample)
        return found[0] if found else None

    print(f"\nYantraStack {__version__}\nThis computer needs a name and an account. Everything can be changed later with: sudo yantra setup\n")
    plan: Json = {"schema": "yantra.setup/v1"}
    plan["name"] = question("Name of this computer", "robot-1", lambda a: part(name=a))
    plan["timezone"] = question("Time zone", "UTC", lambda a: part(timezone=a))
    if any(Path("/sys/class/net").glob("wl*")) and yes("Connect to a Wi-Fi network"):
        wifi = {"name": question("  Name of the network"), "country": question("  Country, two letters", "", lambda a: None if len(a) == 2 and a.isupper() else "Two capital letters, such as IN")}
        while part(network={"wifi": (found := {**wifi, "password": getpass.getpass("  Password of the network: ")})}):
            print("  A Wi-Fi password has 8 to 64 characters")
        plan["network"] = {"wifi": found}
    account = question("Your user name, for this computer and for Studio", "", lambda a: part(account={"name": a, "password": "long enough"}))
    while True:
        password = getpass.getpass("Password, at least 10 characters: ")
        if len(password) < 10:
            print("  That is too short")
        elif getpass.getpass("The same password again: ") == password:
            break
        else:
            print("  The two were different")
    plan["account"] = {"name": account, "password": password}
    plan["reachable"] = yes("May other computers in your network open Studio, encrypted")
    plan["virtual_devices"] = yes("Add the simulated robots and boards, to try things without hardware")
    print()
    return plan


def ask_everywhere() -> tuple[Json, Path]:
    """Ask on the screen and on every serial port that is a console. The first complete answer counts."""
    with contextlib.suppress(OSError):  # keep the messages of the system out of the questions
        Path("/proc/sys/kernel/printk").write_text("3 4 1 3")
        os.kill(1, getattr(signal, "SIGRTMIN", 34) + 21)  # systemd: no more status messages on the console
    consoles = [Path("/dev") / name for name in Path("/sys/class/tty/console/active").read_text().split()] or [Path("/dev/console")]
    waiting: dict[int, tuple[Path, int]] = {}

    def start(console: Path) -> None:
        answer, given = os.pipe()
        child = os.fork()
        if child == 0:
            try:
                os.setsid()
                tty = os.open(console, os.O_RDWR)
                fcntl.ioctl(tty, termios.TIOCSCTTY, 1)
                for fd in (0, 1, 2):
                    os.dup2(tty, fd)
                sys.stdin, sys.stdout = open(0, closefd=False), open(1, "w", buffering=1, closefd=False)  # noqa: SIM115
                os.write(given, json.dumps(ask()).encode())
                os._exit(0)
            except BaseException:
                time.sleep(2)
                os._exit(1)
        os.close(given)
        waiting[answer] = (console, child)

    for console in consoles:
        start(console)
    while True:
        for answer in select.select(list(waiting), [], [])[0]:
            console, child = waiting.pop(answer)
            with open(answer, "rb") as f:
                text = f.read()
            os.waitpid(child, 0)
            if not text:  # nobody there, or Ctrl-C
                start(console)
                continue
            for other in list(waiting):
                os.kill(waiting[other][1], signal.SIGKILL)
                os.waitpid(waiting[other][1], 0)
                os.close(other)
            return json.loads(text), console


@contextlib.contextmanager
def prepared() -> Iterator[Path | None]:
    """A setup file on the boot partition or on a USB stick, if there is one."""
    def look(folder: Path) -> Path | None:
        return next((p for p in (folder / "yantra-setup.json", folder / "yantra-setup.json.txt") if p.is_file()), None)

    for folder in BOOT:
        if path := look(folder):
            yield path
            return
    run("udevadm", "settle", "--timeout=10", check=False)
    disks = json.loads(run("lsblk", "--json", "--list", "--output", "PATH,FSTYPE,MOUNTPOINT"))["blockdevices"]
    stick = Path("/run/yantra-stick")
    for disk in disks:
        if disk["fstype"] not in ("vfat", "exfat") or disk["mountpoint"]:
            continue
        stick.mkdir(exist_ok=True)
        if subprocess.run(["mount", "-o", "nosuid,nodev,noexec", disk["path"], str(stick)], capture_output=True).returncode:
            continue
        try:
            if path := look(stick):
                yield path
                return
        finally:
            run("umount", stick, check=False)
    yield None


def erase(path: Path) -> None:
    """Overwrite a file that holds a password in the place where it lies, then delete it. Opened in the usual way for
    writing it would be emptied first, and a memory card or stick would write the zeros to another place."""
    with path.open("r+b") as f:
        f.write(b"\0" * path.stat().st_size)
        f.flush()
        os.fsync(f.fileno())
    path.unlink()
    os.sync()


def first_start() -> None:
    """Runs at every start. Does something only until the setup is done, and when the certificate runs out."""
    need_root()
    name = os.uname().nodename
    if (SETTINGS / "service.env").exists():
        if certificate(name):
            write(ISSUE, greeting(name, EVERYWHERE in (SETTINGS / "service.env").read_text()))
        return
    with prepared() as path:
        if path:
            failed = path.with_name("yantra-setup-error.txt")
            try:
                set_up(json.loads(path.read_text()))
            except (YantraError, ValueError, OSError) as exc:
                failed.write_text(f"The setup did not work: {exc}\nCorrect {path.name} and start the computer again.\n")
                print(f"The setup did not work: {exc}", flush=True)
            else:
                erase(path)
                failed.unlink(missing_ok=True)
                return
    while True:
        plan, console = ask_everywhere()
        with console.open("w") as screen:
            def say(text: str, screen: Any = screen) -> None:
                print(text, file=screen, flush=True)
            try:
                set_up(plan, say)
                time.sleep(5)  # the login prompt clears the screen
                return
            except (YantraError, OSError) as exc:
                say(f"\nThat did not work: {exc}\nOnce more, from the beginning.")


# --- Health ---

def api_answers() -> Json | None:
    """Ask the API on this computer the way a browser would, with its certificate."""
    options = (SETTINGS / "service.env").read_text()
    port = int(options.partition("--port ")[2].split()[0].strip('"'))
    context = ssl.create_default_context(cafile=str(SETTINGS / "tls.crt"))
    connection = http.client.HTTPSConnection("localhost", port, timeout=5, context=context)
    try:
        connection.request("GET", "/healthz")
        answer = json.loads(connection.getresponse().read())
        return answer if isinstance(answer, dict) else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def ends_again_and_again() -> str:
    """A service that systemd has started several times will not work later either."""
    for unit, name in (("yantrad.service", "The runtime"), ("yantra-api.service", "The API")):
        times = run("systemctl", "show", "--property=NRestarts", "--value", unit, check=False).strip()
        if times.isdigit() and int(times) >= GIVES_UP_AFTER:
            said = run("systemctl", "show", "--property=ExecMainStatus", "--value", unit, check=False).strip()
            return f"{name} ended {times} times right after its start (exit code {said})"
    return ""


def health(patience_s: float = 120) -> Json:
    """Wait until the runtime and the API work with this release. Raises the first problem if they do not."""
    deadline = time.monotonic() + patience_s
    while True:
        problem = ""
        try:
            with Runtime() as r:
                status, checks = r.call("system.status"), r.call("system.doctor")
            if status["version"] != __version__:
                problem = f"The runtime says it is version {status['version']} and not {__version__}"
            elif bad := [c["message"] for c in checks if c["result"] == "fail"]:
                problem = bad[0]
        except YantraError as exc:
            problem = f"The runtime does not answer ({exc.code})"
        if not problem and (SETTINGS / "service.env").exists():
            answer = api_answers()
            if not answer or not answer.get("ok"):
                problem = "Studio and the API do not answer" if not answer else "The API works, but not its database or the runtime"
        if not problem:
            return {"ok": True, "version": __version__}
        if again := ends_again_and_again():
            raise YantraError("UNHEALTHY", again)
        if time.monotonic() > deadline:
            raise YantraError("UNHEALTHY", problem)
        time.sleep(1)


# --- Updates ---

def busy() -> str:
    """Why this is no moment to stop the runtime, or nothing."""
    try:
        with Runtime() as r:
            status = r.call("system.status")
    except YantraError:
        return ""
    if status["tasks"]["active"]:
        return "A task is running or waiting. Finish or cancel it first."
    return "A robot is armed for motion. Disarm it first." if status["safety"]["armed"] else ""


def _change(version: str, switch: Callable[[Callable[[], None]], Json]) -> Json:
    """Change the release, start it and check it. If it does not work, os/recovery/guard puts the one before back, with its data.
    The guard does the same at the next start of the computer, if the power fails in between."""
    if why := busy():
        raise updates.UpdateError("BUSY", why)
    older = updates.state()["previous"] or ""
    saved = json.loads(as_service("--json", "backup", "create", "--reason", f"before {version}"))["backup"]

    def before_switch() -> None:
        run("systemctl", "stop", *SERVICES)
        write(STATE / "pending", f"{version}\n{Path(saved).name}\n{older}\n")

    try:
        done = switch(before_switch)
        run(updates.prefix() / "current/share/system/apply.sh")
        write(STATE / "starts", "0\n")
        run("systemctl", "start", "--no-block", *reversed(SERVICES))
        run("/usr/lib/yantrastack/guard", "health", check=False)
    finally:
        run("systemctl", "start", "--no-block", *reversed(SERVICES), check=False)
    updates.tidy()
    result = last_update() or {}
    if not result.get("ok") or result.get("version") != version:
        raise updates.UpdateError("UPDATE_UNDONE", f"Release {version} did not work here, so {updates.state()['current']} is in use again. The reason: {result.get('error') or 'unknown'}.")
    return done


def update(path: Path) -> Json:
    """Install a signed release."""
    need_root()
    info, _ = updates.check(path, SETTINGS)
    return _change(info["version"], lambda before_switch: updates.install(path, home=SETTINGS, before_switch=before_switch))


def go_back() -> Json:
    """Use the release before again."""
    need_root()
    there = updates.state()["previous"]
    if not there:
        raise updates.UpdateError("NO_OLDER_VERSION", "There is no previous release to go back to.")
    return _change(there, lambda before_switch: updates.rollback(before_switch=before_switch))


def last_update() -> Json | None:
    try:
        found = json.loads((STATE / "update.json").read_text())
        return found if isinstance(found, dict) else None
    except (OSError, ValueError):
        return None


def request_update(home: Path, source: Path | None) -> None:
    """Called by the API, which may not install anything itself: leave the wish where the updater looks for it."""
    folder = home / REQUEST.parent
    folder.mkdir(mode=0o700, exist_ok=True)
    if source:
        source.replace(folder / "release.yup")
    new = folder / ".request"
    new.write_text(json.dumps({"action": "install" if source else "rollback"}))
    new.replace(home / REQUEST)


def requested(home: Path) -> bool:
    return (home / REQUEST).exists() or (STATE / "installing").exists()


def answer_request() -> None:
    """The updater, as root. The folder belongs to the services, so nothing in it is trusted, not even its links."""
    need_root()
    request, release, mine = HOME / REQUEST, HOME / REQUEST.with_name("release.yup"), STATE / "release.yup"
    write(STATE / "installing", "")
    try:
        with os.fdopen(os.open(request, os.O_RDONLY | os.O_NOFOLLOW)) as f:
            action = json.loads(f.read(1000)).get("action")
        request.unlink()
        if action == "rollback":
            go_back()
        elif action == "install":
            with os.fdopen(os.open(release, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source, mine.open("wb") as target:
                shutil.copyfileobj(source, target)
            release.unlink()
            update(mine)
    except (YantraError, OSError, ValueError, subprocess.SubprocessError) as exc:
        now = updates.state()["current"]
        if not isinstance(exc, updates.UpdateError) or exc.code != "UPDATE_UNDONE":
            write(STATE / "update.json", json.dumps({"version": None, "now": now, "ok": False, "error": str(exc), "at": int(time.time() * 1000)}) + "\n")
        raise
    finally:
        for path in (request, mine, STATE / "installing"):
            path.unlink(missing_ok=True)

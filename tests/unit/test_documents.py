"""The documents: links lead somewhere, commands exist, and what is written about versions and machines is so."""

import json
import re
import shlex
import subprocess
import sys

import pytest
from conftest import ROOT
from yantrastack import machine
from yantrastack.cli.main import build_parser

ELSEWHERE = {"node_modules", "third_party", "build", "dist", "install", "log", "docs/reference"}


def _documents():
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    return [ROOT / name for name in listed if name and (ROOT / name).exists() and not ELSEWHERE & set(name.split("/"))]


DOCUMENTS = _documents() if (ROOT / ".git").exists() else sorted([*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")])


def _name(path):
    return path.relative_to(ROOT).as_posix()


def _prose(text):
    """Without blocks of code, in which brackets and hashes mean something else."""
    return re.sub(r"^( *)```.*?^\1```", "", text, flags=re.M | re.S)


def _anchors(path):
    """The names that GitHub gives to the headings."""
    out = set()
    for heading in re.findall(r"^#+ +(.*)$", _prose(path.read_text()), re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "")
        out.add(re.sub(r"[^\w\- ]", "", plain.strip().lower()).replace(" ", "-"))
    return out


@pytest.mark.parametrize("path", DOCUMENTS, ids=_name)
def test_links_lead_somewhere(path):
    broken = []
    for target in re.findall(r"\]\(([^()\s]+)\)", _prose(path.read_text())):
        if re.match(r"[a-z]+:", target):
            continue
        file, _, anchor = target.partition("#")
        there = (path.parent / file).resolve() if file else path
        if not there.exists() or (anchor and there.suffix == ".md" and anchor not in _anchors(there)):
            broken.append(target)
    assert not broken, f"{_name(path)} links to what does not exist: {broken}"


def _commands(text):
    """Every yantra command in the blocks for a shell and in the middle of a sentence."""
    for command in re.findall(r"`(yantra [a-z][^`]*)`", _prose(text)):
        yield shlex.split(command)[1:]
    for block in re.findall(r"^ *```(?:bash|sh)?\n(.*?)^ *```", text, re.M | re.S):
        for line in block.replace("\\\n", " ").split("\n"):
            for part in re.split(r"\s(?:&&|\|)\s", re.sub(r"\s#.*$", "", " " + line).strip()):
                command = re.sub(r"^(?:[A-Z_]+=\S+ |sudo |docker compose (?:exec|run) (?:-\S+ )*yantra )+", "", part.removeprefix("$ "))
                if command.startswith("yantra "):
                    yield shlex.split(re.split(r" [<>]", command)[0])[1:]


def test_every_command_in_the_documents_exists(capsys, monkeypatch):
    monkeypatch.setattr(machine, "managed", lambda: True)  # there are two more on an installed system
    parser, wrong, seen = build_parser(), [], 0
    for path in DOCUMENTS:
        for words in _commands(path.read_text()):
            seen += 1
            try:
                parser.parse_args([w for w in words if w not in ("...", "…")])
            except SystemExit as end:
                message = capsys.readouterr().err
                known = "following arguments are required" in message or re.search(r"invalid choice: '[A-Z]+'", message)  # a name alone, or LEVEL
                if end.code and not known:
                    wrong.append(f"{_name(path)}: yantra {' '.join(words)}\n    {message.strip().splitlines()[-1]}")
    assert not wrong, "\n".join(wrong)
    assert seen > 100, "The commands were not found"


def test_the_reference_fits_the_code():
    done = subprocess.run([sys.executable, "scripts/docs.py", "--check"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_every_place_names_the_same_version():
    done = subprocess.run([sys.executable, "scripts/version.py"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    version = done.stdout.split()[-1]
    assert re.search(rf"^## {re.escape(version)}\b", (ROOT / "CHANGELOG.md").read_text(), re.M), "The release page takes its text from there"


def test_every_driver_is_in_the_hardware_table():
    text = (ROOT / "HARDWARE_SUPPORT.md").read_text()
    for path in sorted((ROOT / "drivers").glob("**/driver.json")):
        manifest = json.loads(path.read_text())
        assert f"| `{manifest['name']}` {manifest['version']} |" in text, f"HARDWARE_SUPPORT.md does not name {manifest['name']} {manifest['version']}"


def test_the_pipeline_uses_exactly_these_actions():
    """A name such as v4 can be pointed at something else later. A commit cannot."""
    found = [line.strip() for path in (ROOT / ".github/workflows").glob("*.yml") for line in path.read_text().split("\n") if "uses:" in line]
    assert found and not [line for line in found if not re.search(r"uses: [\w./-]+@[0-9a-f]{40} # v[\d.]+$", line)]


def test_nothing_personal_is_published():
    for path in DOCUMENTS:
        text = path.read_text()
        assert not re.search(r"/(?:Users|home)/(?!yantra\b|USER\b|NAME\b)[a-z]", text), f"{_name(path)} holds the path of somebody's folder"
        assert not re.search(r"[\w.]+@(?:gmail|outlook|yahoo|icloud)\.", text), f"{_name(path)} holds a private address"

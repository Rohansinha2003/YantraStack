"""System updates: only a signed release for this computer, tested before the switch, with a way back.

The releases here are small stand-ins: two scripts that print a version. The real archive is
checked by scripts/package.sh, which installs what it built.
"""

import io
import tarfile

import pytest
from conftest import raises
from yantrastack import packaging, updates


def script(text: str) -> bytes:
    return f"#!/bin/sh\n{text}\n".encode()


@pytest.fixture
def place(tmp_path, monkeypatch):
    """An installation with version 0.3.0 and the publisher's key."""
    monkeypatch.setenv("YANTRA_HOME", str(tmp_path / "home"))
    packaging.create_key("release-test", tmp_path / "home")
    base = tmp_path / "opt"
    (base / "releases/0.3.0").mkdir(parents=True)
    (base / "current").symlink_to("releases/0.3.0")
    return base


@pytest.fixture
def update(tmp_path):
    def make(version, *, key="release-test", says=None, extra=(), name="update.yup"):
        archive = tmp_path / "release.tar.gz"
        with tarfile.open(archive, "w:gz") as t:
            for path, content in (("bin/yantrad", script(f"echo yantrad {says or version}")), *extra):
                member = tarfile.TarInfo(path)
                member.mode, member.size = 0o755, len(content)
                t.addfile(member, io.BytesIO(content))
        return updates.pack(archive, version, tmp_path / name, key)
    return make


def python_for(release):
    """Stands in for creating the release's Python environment."""
    target = release / "python/bin/python"
    target.parent.mkdir(parents=True)
    target.write_bytes(script(f"echo YantraStack {release.name}"))
    target.chmod(0o755)


def install(path, base, **options):
    return updates.install(path, base=base, prepare_release=python_for, **options)


def test_install_and_go_back(place, update):
    assert install(update("0.4.0"), place) == {"version": "0.4.0", "previous": "0.3.0", "path": str(place / "releases/0.4.0")}
    assert updates.state(place) == {"current": "0.4.0", "previous": "0.3.0"}
    assert updates.rollback(place) == {"version": "0.3.0", "previous": "0.4.0"}
    assert updates.state(place) == {"current": "0.3.0", "previous": "0.4.0"}, "and forward again if wanted"
    updates.rollback(place)
    install(update("0.5.0"), place)
    assert updates.state(place) == {"current": "0.5.0", "previous": "0.4.0"}
    assert sorted(p.name for p in (place / "releases").iterdir()) == ["0.4.0", "0.5.0"], "older releases are removed"


def test_whoever_checks_a_new_release_can_go_back_until_then(place, update):
    """On a robot, the release is only kept after everything has started with it. See os/recovery/guard."""
    def releases():
        return sorted(p.name for p in (place / "releases").iterdir())
    install(update("0.4.0"), place)
    seen = []
    install(update("0.5.0"), place, before_switch=lambda: seen.append(updates.state(place)))
    assert seen == [{"current": "0.4.0", "previous": "0.3.0"}], "until now nothing has changed, so a power cut does no harm"
    assert releases() == ["0.3.0", "0.4.0", "0.5.0"]
    updates.tidy(place)
    assert releases() == ["0.4.0", "0.5.0"]
    updates.rollback(place, before_switch=lambda: seen.append(updates.state(place)))
    assert seen[1] == {"current": "0.5.0", "previous": "0.4.0"} and updates.state(place) == {"current": "0.4.0", "previous": "0.5.0"}


def test_what_is_refused_changes_nothing(place, update, tmp_path):
    packaging.create_key("developer", tmp_path / "home")
    with raises("UNTRUSTED_PUBLISHER"):  # may sign applications, not the system
        install(update("0.4.0", key="developer"), place)
    good = update("0.4.0")
    damaged = tmp_path / "damaged.yup"
    data = bytearray(good.read_bytes())
    at = data.index(b"\x1f\x8b") + 40  # inside the compressed release
    data[at] ^= 1
    damaged.write_bytes(data)
    with raises("INVALID_UPDATE"):
        install(damaged, place)
    (tmp_path / "text.yup").write_text("hello")
    with raises("INVALID_UPDATE"):
        install(tmp_path / "text.yup", place)
    with raises("OLDER_VERSION"):
        install(update("0.2.9"), place)
    with raises("SAME_VERSION"):
        install(update("0.3.0"), place)
    assert updates.state(place) == {"current": "0.3.0", "previous": None}
    with raises("NO_OLDER_VERSION"):
        updates.rollback(place)


def test_an_update_for_another_computer(place, update, monkeypatch):
    good = update("0.4.0")
    monkeypatch.setattr(updates, "target_name", lambda: "linux-riscv64")
    with raises("WRONG_TARGET"):
        install(good, place)


def test_a_release_that_does_not_work_is_removed(place, update):
    with raises("SELF_CHECK_FAILED"):
        install(update("0.4.0", says="something else"), place)
    with raises("SELF_CHECK_FAILED"):  # a path that would leave the folder
        install(update("0.4.0", extra=[("../../outside", b"x")]), place)
    assert not (place / "releases/0.4.0").exists() and not (place.parent / "outside").exists()
    assert updates.state(place) == {"current": "0.3.0", "previous": None}


def test_an_unfinished_release_is_not_one_to_go_back_to(place, update):
    """0.4.0 was taken back, and the power fails while it is installed for the second time."""
    install(update("0.4.0"), place)
    updates.rollback(place)
    assert updates.state(place) == {"current": "0.3.0", "previous": "0.4.0"}

    def power_cut(release):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        updates.install(update("0.4.0"), base=place, prepare_release=power_cut)
    assert (place / "releases/0.4.0").exists() and updates.state(place) == {"current": "0.3.0", "previous": None}
    install(update("0.4.0"), place)
    assert updates.state(place) == {"current": "0.4.0", "previous": "0.3.0"}


def test_a_source_checkout_is_updated_with_git():
    with raises("SOURCE_CHECKOUT"):
        updates.prefix()

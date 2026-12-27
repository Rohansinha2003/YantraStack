"""The first setup of a computer. Most of it is tested in virtual machines, by tests/image."""

import os
import sys

from yantrastack import machine


def test_a_file_with_a_password_is_overwritten_where_it_lies(tmp_path):
    """If it were emptied first, a memory card would write the zeros to another place, and the password could still be read."""
    path, kept, flags = tmp_path / "yantra-setup.json", tmp_path / "kept", []
    path.write_text('{"password": "correct horse battery"}')
    os.link(path, kept)  # shows what became of the content when the name is gone
    size = path.stat().st_size

    def watch(event, args):
        if event == "open" and str(args[0]) == str(path):
            flags.append(args[2])

    sys.addaudithook(watch)
    machine.erase(path)
    assert not path.exists() and kept.read_bytes() == b"\0" * size
    assert flags and not any(f & os.O_TRUNC for f in flags)

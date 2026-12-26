"""Turns a qcow2 disk image, as Ubuntu publishes them, into a raw one for the virtual machine.

    python -I os/vm/qcow2.py SOURCE.img TARGET.raw [SIZE_IN_GB]

Reads version 2 and 3 images without backing files or encryption. Empty parts stay holes in the target.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

OFFSET = 0x00FFFFFFFFFFFE00


def convert(source: Path, target: Path, size_gb: int = 0) -> None:
    with source.open("rb") as f, target.open("wb") as out:
        head = f.read(104)
        magic, version, backing, _, bits, size, encrypted, entries, table = struct.unpack(">4sIQIIQIIQ", head[:48])
        if magic != b"QFI\xfb" or version not in (2, 3) or backing or encrypted:
            sys.exit(f"{source} is not a plain qcow2 image")
        if version == 3 and struct.unpack(">Q", head[72:80])[0] & ~0b1001:  # dirty, compression type
            sys.exit(f"{source} uses features that this program does not know")
        if version == 3 and struct.unpack(">Q", head[72:80])[0] & 0b1000 and f.seek(104) and f.read(1) != b"\0":
            sys.exit(f"{source} is compressed with zstd, which this program does not know")
        cluster, per_table = 1 << bits, (1 << bits) // 8
        f.seek(table)
        first = struct.unpack(f">{entries}Q", f.read(entries * 8))
        for i, entry in enumerate(first):
            if not (second := entry & OFFSET):
                continue
            f.seek(second)
            for j, e in enumerate(struct.unpack(f">{per_table}Q", f.read(cluster))):
                at = (i * per_table + j) * cluster
                if e >> 62 & 1:  # compressed: address and length in one number
                    shift = 62 - (bits - 8)
                    start, sectors = e & ((1 << shift) - 1), (e >> shift & ((1 << (bits - 8)) - 1)) + 1
                    f.seek(start)
                    data = zlib.decompressobj(-12).decompress(f.read(sectors * 512 - start % 512), cluster)
                elif not (e & OFFSET) or e & 1:
                    continue
                else:
                    f.seek(e & OFFSET)
                    data = f.read(cluster)
                out.seek(at)
                out.write(data)
        out.truncate(max(size, size_gb << 30))


if __name__ == "__main__":
    convert(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 0)

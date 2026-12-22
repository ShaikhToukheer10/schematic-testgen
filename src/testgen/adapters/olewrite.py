"""Write a single-stream OLE2 compound file.

``olefile`` reads ``.SchDoc`` containers. This writer produces a version-3
compound file with one stream so tests and fixture builders can emit a
synthetic Altium schematic without Altium itself.
"""

from __future__ import annotations

import struct
from pathlib import Path

_FREE = 0xFFFFFFFF
_EOC = 0xFFFFFFFE
_FATSECT = 0xFFFFFFFD
_NOSTREAM = 0xFFFFFFFF
_SECTOR = 512
_DIR = 128


def _pad(data: bytes, size: int) -> bytes:
    extra = (-len(data)) % size
    return data + (b"\x00" * extra)


def _dir_entry(
    name: str,
    kind: int,
    *,
    child: int = _NOSTREAM,
    start: int = _EOC,
    size: int = 0,
) -> bytes:
    encoded = name.encode("utf-16le") + b"\x00\x00"
    if len(encoded) > 64:
        raise ValueError(f"OLE directory name is too long: {name}")
    entry = bytearray(64)
    entry[: len(encoded)] = encoded
    entry += struct.pack("<H", len(encoded))
    entry += struct.pack("<BB", kind, 1)
    entry += struct.pack("<III", _NOSTREAM, _NOSTREAM, child)
    entry += b"\x00" * 16
    entry += struct.pack("<I", 0)
    entry += b"\x00" * 16
    entry += struct.pack("<I", start)
    entry += struct.pack("<Q", size)
    if len(entry) != _DIR:
        raise RuntimeError("OLE directory entry is not 128 bytes")
    return bytes(entry)


def write_ole_stream(path: Path, stream_name: str, payload: bytes) -> None:
    """Write ``payload`` as ``stream_name`` inside a new OLE2 file."""

    data = bytes(payload)
    data_sectors = max(1, (len(data) + _SECTOR - 1) // _SECTOR) if data else 1
    fat_sectors = 1
    while True:
        total = fat_sectors + 1 + data_sectors
        needed = (total + 127) // 128
        if needed <= fat_sectors:
            break
        fat_sectors = needed
    dir_sector = fat_sectors
    data_start = fat_sectors + 1
    fat = [_FREE] * (fat_sectors * 128)
    for index in range(fat_sectors):
        fat[index] = _FATSECT
    fat[dir_sector] = _EOC
    for index in range(data_sectors):
        sector = data_start + index
        fat[sector] = _EOC if index == data_sectors - 1 else sector + 1
    header = bytearray(512)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHHH", header, 0x18, 0x003E, 0x0003, 0xFFFE, 9, 6, 0)
    struct.pack_into("<I", header, 0x2C, fat_sectors)
    struct.pack_into("<I", header, 0x30, dir_sector)
    struct.pack_into("<I", header, 0x38, 4096)
    struct.pack_into("<I", header, 0x3C, _EOC)
    struct.pack_into("<I", header, 0x44, _EOC)
    for index in range(109):
        value = index if index < fat_sectors else _FREE
        struct.pack_into("<I", header, 0x4C + index * 4, value)
    directory = (
        _dir_entry("Root Entry", 5, child=1, start=_EOC, size=0)
        + _dir_entry(stream_name, 2, start=data_start, size=len(data))
        + _dir_entry("", 0)
        + _dir_entry("", 0)
    )
    fat_bytes = b"".join(struct.pack("<I", item) for item in fat)
    blob = bytes(header) + fat_bytes + directory + _pad(data or b"\x00", _SECTOR * data_sectors)
    Path(path).write_bytes(blob)

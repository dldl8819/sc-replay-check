"""Write small synthetic SC:R replays ("seRS" format) for tests, so no real replay is needed."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

PROTOSS, TERRAN, ZERG = 2, 1, 0


def _section(data: bytes) -> bytes:
    chunks = [data[i:i + 8192] for i in range(0, len(data), 8192)]
    out = struct.pack("<II", 0, len(chunks))
    for ch in chunks:
        z = zlib.compress(ch)
        body = z if len(z) < len(ch) else ch
        out += struct.pack("<I", len(body)) + body
    return out


def select(pid: int, tags, code: int = 0x63) -> bytes:
    tags = list(tags)
    return bytes([pid, code, len(tags)]) + b"".join(struct.pack("<HH", t, 0) for t in tags)


def right_click(pid: int, x: int, y: int, target_type: int = 228) -> bytes:
    return bytes([pid, 0x60]) + struct.pack("<HHHHHB", x, y, 0, 0, target_type, 0)


def attack_move(pid: int, x: int, y: int) -> bytes:
    return bytes([pid, 0x61]) + struct.pack("<HHHHHBB", x, y, 0, 0, 228, 14, 0)


def hotkey(pid: int, kind: int, group: int) -> bytes:
    return bytes([pid, 0x13, kind, group])


def train(pid: int, unit: int = 65) -> bytes:
    return bytes([pid, 0x1F]) + struct.pack("<H", unit)


def morph(pid: int, unit: int = 37) -> bytes:
    return bytes([pid, 0x23]) + struct.pack("<H", unit)


def build(pid: int) -> bytes:
    return bytes([pid, 0x0C]) + struct.pack("<BHHH", 30, 10, 10, 156)


def write_replay(path: Path, frames: int, players, commands: dict[int, list[bytes]],
                 replay_id: bytes = b"seRS", map_name: str = "Test Map") -> Path:
    """players: [(pid, name, race, team)]; commands: {frame: [command bytes, ...]}"""
    hdr = bytearray(0x279)
    hdr[0] = 1
    struct.pack_into("<I", hdr, 1, frames)
    struct.pack_into("<I", hdr, 8, 1763700000)
    m = map_name.encode()
    hdr[0x61:0x61 + len(m)] = m
    for i, (pid, name, race, team) in enumerate(players):
        o = 0xA1 + i * 36
        struct.pack_into("<H", hdr, o, i)
        hdr[o + 4], hdr[o + 8], hdr[o + 9], hdr[o + 10] = pid, 2, race, team
        n = name.encode()
        hdr[o + 11:o + 11 + len(n)] = n

    stream = bytearray()
    for frame in sorted(commands):
        block = b""
        for c in commands[frame]:
            if len(block) + len(c) > 255:  # a block holds at most 255 bytes; a frame may span blocks
                stream += struct.pack("<IB", frame, len(block)) + block
                block = b""
            block += c
        if block:
            stream += struct.pack("<IB", frame, len(block)) + block

    data = _section(replay_id) + struct.pack("<I", 0) + _section(bytes(hdr))
    data += _section(struct.pack("<I", len(stream))) + _section(bytes(stream))
    path.write_bytes(data)
    return path

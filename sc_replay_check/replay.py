"""StarCraft: Remastered replay reader: header and command stream, standard library only.

Supports the replay format written by StarCraft: Remastered 1.21 and later ("seRS", zlib).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

FPS = 1000 / 42  # game frames per second at "fastest" speed

# parameter sizes of fixed-size commands (BW 1.16 plus the SC:R 1.21 additions)
FIXED = {
    0x05: 0, 0x08: 0, 0x0C: 7, 0x0D: 2, 0x0E: 4, 0x0F: 1, 0x10: 0, 0x11: 0, 0x12: 4,
    0x13: 2, 0x14: 9, 0x15: 10, 0x18: 0, 0x19: 0, 0x1A: 1, 0x1B: 0, 0x1C: 0, 0x1D: 0,
    0x1E: 1, 0x1F: 2, 0x20: 2, 0x21: 1, 0x22: 1, 0x23: 2, 0x25: 1, 0x26: 1, 0x27: 0,
    0x28: 1, 0x29: 2, 0x2A: 0, 0x2B: 1, 0x2C: 1, 0x2D: 1, 0x2E: 0, 0x2F: 4, 0x30: 1,
    0x31: 0, 0x32: 1, 0x33: 0, 0x34: 0, 0x35: 2, 0x36: 0, 0x37: 6, 0x38: 0, 0x39: 0,
    0x3A: 1, 0x3B: 1, 0x3C: 0, 0x3D: 1, 0x3E: 5, 0x3F: 7, 0x40: 17, 0x41: 2, 0x42: 1,
    0x43: 1, 0x44: 2, 0x45: 2, 0x48: 12, 0x54: 0, 0x55: 1, 0x56: 9, 0x57: 1, 0x58: 4,
    0x5A: 0, 0x5B: 0, 0x5C: 81, 0x60: 11, 0x61: 12, 0x62: 4,
}
# selection commands: name and bytes per unit
SELECTS = {0x09: ("Select", 2), 0x0A: ("SelectAdd", 2), 0x0B: ("SelectRemove", 2),
           0x63: ("Select", 4), 0x64: ("SelectAdd", 4), 0x65: ("SelectRemove", 4)}
NAMES = {
    0x05: "KeepAlive", 0x0C: "Build", 0x13: "Hotkey", 0x14: "RightClick", 0x15: "TargetedOrder",
    0x1A: "Stop", 0x1E: "ReturnCargo", 0x1F: "Train", 0x20: "CancelTrain", 0x21: "Cloak",
    0x23: "UnitMorph", 0x28: "UnloadAll", 0x2A: "MergeArchon", 0x2B: "Hold", 0x30: "Tech",
    0x32: "Upgrade", 0x35: "BuildingMorph", 0x37: "Sync", 0x57: "LeaveGame",
    0x58: "MinimapPing", 0x5A: "MergeDarkArchon", 0x5C: "Chat", 0x60: "RightClick",
    0x61: "TargetedOrder", 0x62: "Unload",
}
RACES = {0: "Z", 1: "T", 2: "P"}

HOTKEY_ASSIGN, HOTKEY_RECALL, HOTKEY_ADD = 0, 1, 2


class ReplayError(Exception):
    """The file is not a replay this reader understands."""


@dataclass(slots=True)
class Player:
    pid: int
    name: str
    race: str
    team: int


@dataclass(slots=True)
class Command:
    frame: int
    pid: int
    type: int
    name: str
    tags: tuple[int, ...] = ()  # selected units (unit index + recycle bits)
    x: int | None = None
    y: int | None = None
    target_type: int | None = None
    order: int | None = None
    hotkey: int | None = None  # HOTKEY_ASSIGN / HOTKEY_RECALL / HOTKEY_ADD
    group: int | None = None
    unit: int | None = None    # unit type of Train / UnitMorph


@dataclass
class Replay:
    path: Path
    frames: int
    started: datetime | None
    map_name: str
    players: dict[int, Player]
    commands: list[Command]
    unknown: dict[int, int] = field(default_factory=dict)

    @property
    def seconds(self) -> float:
        return self.frames / FPS


class _Reader:
    def __init__(self, data: bytes):
        self.d, self.p = data, 0

    def u32(self) -> int:
        if self.p + 4 > len(self.d):
            raise ReplayError("파일이 중간에 끝났어요")
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def take(self, n: int) -> bytes:
        if self.p + n > len(self.d):
            raise ReplayError("파일이 중간에 끝났어요")
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def section(self, size: int) -> bytes:
        self.u32()  # checksum
        chunks = self.u32()
        out = bytearray()
        for _ in range(chunks):
            n = self.u32()
            raw = self.take(n)
            expect = min(size - len(out), 8192)
            if n < expect:
                try:
                    out += zlib.decompress(raw)
                except zlib.error as e:
                    raise ReplayError("압축을 풀 수 없어요 (옛 버전 리플은 지원하지 않아요)") from e
            else:
                out += raw
        if len(out) < size:
            raise ReplayError("리플 구간이 짧아요")
        return bytes(out[:size])


def _cut_utf8(b: bytes) -> bytes:
    """Fixed-size fields can end in the middle of a UTF-8 character: drop that broken tail."""
    for i in range(len(b) - 1, max(len(b) - 4, -1), -1):
        if b[i] < 0x80:
            return b
        if b[i] >= 0xC0:
            need = 2 if b[i] < 0xE0 else 3 if b[i] < 0xF0 else 4
            return b[:i] if len(b) - i < need else b
    return b


def _text(b: bytes) -> str:
    b = b.split(b"\0")[0]
    for data, enc in ((b, "utf-8"), (_cut_utf8(b), "utf-8"), (b, "cp949")):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def _parse_commands(data: bytes) -> tuple[list[Command], dict[int, int]]:
    out: list[Command] = []
    unknown: dict[int, int] = {}
    p = 0
    while p + 5 <= len(data):
        frame, size = struct.unpack_from("<IB", data, p)
        p += 5
        end = min(p + size, len(data))
        while p + 2 <= end:
            pid, t = data[p], data[p + 1]
            q = p + 2
            if t in SELECTS:
                name, width = SELECTS[t]
                cnt = data[q]
                tags = tuple(struct.unpack_from("<H", data, q + 1 + k * width)[0] for k in range(cnt))
                out.append(Command(frame, pid, t, name, tags=tags))
                q += 1 + cnt * width
            elif t in (0x06, 0x07):  # save / load game: 4 bytes + text
                q = data.index(b"\0", q + 4) + 1
                out.append(Command(frame, pid, t, "SaveLoad"))
            elif t in FIXED:
                c = Command(frame, pid, t, NAMES.get(t, f"0x{t:02X}"))
                if t == 0x13:
                    c.hotkey, c.group = data[q], data[q + 1]
                elif t in (0x14, 0x60):
                    c.x, c.y = struct.unpack_from("<HH", data, q)
                    c.target_type = struct.unpack_from("<H", data, q + (6 if t == 0x14 else 8))[0]
                elif t in (0x15, 0x61):
                    c.x, c.y = struct.unpack_from("<HH", data, q)
                    c.target_type = struct.unpack_from("<H", data, q + (6 if t == 0x15 else 8))[0]
                    c.order = data[q + (8 if t == 0x15 else 10)]
                elif t in (0x1F, 0x23):
                    c.unit = struct.unpack_from("<H", data, q)[0]
                out.append(c)
                q += FIXED[t]
            else:  # unknown command: the block size still tells where the frame ends
                unknown[t] = unknown.get(t, 0) + 1
                q = end
            p = q
        p = end
    return out, unknown


def read_replay(path: str | Path) -> Replay:
    path = Path(path)
    r = _Reader(path.read_bytes())
    rid = r.section(4)
    if rid == b"reRS":
        raise ReplayError("옛 형식 리플이에요. 스타크래프트 리마스터 1.21 이후 리플만 읽을 수 있어요")
    if rid != b"seRS":
        raise ReplayError("스타크래프트 리플 파일이 아니에요")
    r.u32()  # offset of the SC:R extension sections
    hdr = r.section(0x279)
    cmd_len = struct.unpack("<I", r.section(4))[0]
    cmds = r.section(cmd_len) if cmd_len else b""

    frames = struct.unpack_from("<I", hdr, 1)[0]
    stamp = struct.unpack_from("<I", hdr, 8)[0]
    started = datetime.fromtimestamp(stamp) if stamp else None
    players: dict[int, Player] = {}
    for i in range(12):
        o = 0xA1 + i * 36
        pid, ptype, race, team = hdr[o + 4], hdr[o + 8], hdr[o + 9], hdr[o + 10]
        name = _text(hdr[o + 11:o + 36])
        if ptype == 2 and name:  # human players only (1 = computer)
            players[pid] = Player(pid, name, RACES.get(race, "?"), team)
    commands, unknown = _parse_commands(cmds)
    return Replay(path, frames, started, _text(hdr[0x61:0x61 + 26]), players, commands, unknown)

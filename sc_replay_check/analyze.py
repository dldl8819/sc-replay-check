"""Per-player checks for inputs a human hand cannot produce."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .replay import FPS, HOTKEY_ADD, HOTKEY_ASSIGN, HOTKEY_RECALL, Command, Player, Replay

SELECT_LIMIT = 12            # the game selects at most 12 units at once
MACRO_FRAMES_STRONG = 10     # this many multi-group frames over the limit = macro
PEAK_APM_CHECK = 2500        # holding one hotkey down measured ~1,900 (Windows max key repeat)
BURST_COMMANDS = 6           # commands inside one frame (1/24 s) that count as a burst
BURST_FRAMES_CHECK = 10
MOMENT_GAP = 48              # frames (2 s) between two separate macro moments
MOVES = {"RightClick", "TargetedOrder"}
ONE_BUILDING = {"Train", "Tech", "Upgrade", "BuildingMorph"}  # larva morphs may be grouped legally
PRODUCTION = ONE_BUILDING | {"UnitMorph"}
MADE_BY_UNITS = {73, 85}     # interceptor, scarab: carriers and reavers may be selected together

NORMAL, CHECK, SUSPECT = "정상", "확인 필요", "매크로 의심"


def game_time(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60:02d}:{s % 60:02d}"


@dataclass
class Moment:
    """Consecutive frames where several selections over the limit were sent to one point."""
    start: float  # game seconds
    end: float
    frames: int
    groups: int  # most selections inside one frame
    units: int   # most units inside one frame
    known_workers: int
    attack_orders: int

    @property
    def kind(self) -> str:
        if self.known_workers == 0:
            return "병력으로 보임"
        return "일꾼 + 공격 명령" if self.attack_orders else "일꾼"


@dataclass
class PlayerResult:
    player: Player
    commands: int
    apm: int
    peak_apm: int
    max_per_frame: int
    burst_frames: int
    over_limit_selects: int
    macro_frames: int
    multi_building_production: int
    production: int
    moments: list[Moment] = field(default_factory=list)
    verdict: str = NORMAL
    reasons: list[str] = field(default_factory=list)


@dataclass
class Result:
    replay: Replay
    players: list[PlayerResult]


def _peak_apm(frames: list[int]) -> int:
    window = round(FPS)  # one second
    best = j = 0
    for i in range(len(frames)):
        while frames[i] - frames[j] >= window:
            j += 1
        best = max(best, i - j + 1)
    return round(best * 60 * FPS / window)


def _check_player(player: Player, cmds: list[Command], minutes: float) -> PlayerResult:
    by_frame: dict[int, list[Command]] = defaultdict(list)
    for c in cmds:
        by_frame[c.frame].append(c)

    # follow the selection (selects and hotkeys) to see what each command applied to
    sel: list[int] | None = []
    clicked = True  # the selection came from clicking (Select), not from recalling a hotkey group
    groups: dict[int, list[int]] = {}
    workers: set[int] = set()
    over = multi_prod = production = 0
    for c in cmds:
        if c.name == "Select":
            sel = list(c.tags)
            clicked = True
            over += len(c.tags) > SELECT_LIMIT
        elif c.name == "SelectAdd":
            over += len(c.tags) > SELECT_LIMIT
            sel = None if sel is None else sel + [t for t in c.tags if t not in sel]
        elif c.name == "SelectRemove":
            sel = None if sel is None else [t for t in sel if t not in c.tags]
        elif c.name == "Hotkey":
            if c.hotkey == HOTKEY_ASSIGN:
                groups[c.group] = list(sel) if sel is not None else []
            elif c.hotkey == HOTKEY_ADD and sel is not None:
                g = groups.setdefault(c.group, [])
                g += [t for t in sel if t not in g]
            elif c.hotkey == HOTKEY_RECALL:
                sel = list(groups[c.group]) if c.group in groups else None
                clicked = False
        elif c.name in ("Build", "ReturnCargo") and sel:
            workers.update(sel)
        if c.name in PRODUCTION:
            production += 1
            # Only selections made by clicking count here. Real replays add workers to a Nexus's
            # hotkey group (Shift+number) and keep training from that group, so a tracked group
            # holding several units does not mean the game had several buildings selected.
            if (c.name in ONE_BUILDING and c.unit not in MADE_BY_UNITS and clicked
                    and sel is not None and len(sel) >= 2):
                multi_prod += 1

    # several selections sent to one point inside one frame, more units than one selection holds
    macro: list[tuple[int, int, set[int], int]] = []
    for f, l in sorted(by_frame.items()):
        sels = [c for c in l if c.name == "Select"]
        moves = [c for c in l if c.name in MOVES]
        if len(sels) < 2 or len(moves) < 2:
            continue
        units = [t for s in sels for t in s.tags]
        if (len(units) > SELECT_LIMIT and len(units) == len(set(units))
                and len({(m.x, m.y) for m in moves}) == 1):
            attacks = sum(1 for m in moves if m.name == "TargetedOrder")
            macro.append((f, len(sels), set(units), attacks))

    moments: list[Moment] = []
    run: list[tuple[int, int, set[int], int]] = []
    for item in macro + [None]:
        if run and (item is None or item[0] - run[-1][0] > MOMENT_GAP):
            union = set().union(*(r[2] for r in run))
            moments.append(Moment(
                start=run[0][0] / FPS, end=run[-1][0] / FPS, frames=len(run),
                groups=max(r[1] for r in run), units=max(len(r[2]) for r in run),
                known_workers=len(union & workers), attack_orders=sum(r[3] for r in run)))
            run = []
        if item is not None:
            run.append(item)

    frames = [c.frame for c in cmds]
    per_frame = [len(l) for l in by_frame.values()]
    r = PlayerResult(
        player=player, commands=len(cmds),
        apm=round(len(cmds) / minutes) if minutes > 0 else 0,
        peak_apm=_peak_apm(frames) if frames else 0,
        max_per_frame=max(per_frame, default=0),
        burst_frames=sum(1 for n in per_frame if n >= BURST_COMMANDS),
        over_limit_selects=over, macro_frames=len(macro),
        multi_building_production=multi_prod, production=production, moments=moments)
    _judge(r)
    return r


def _judge(r: PlayerResult) -> None:
    strong, check = [], []
    if r.over_limit_selects:
        strong.append(f"한 번에 13마리 이상을 선택한 명령 {r.over_limit_selects}번 (게임에서는 12마리가 한계)")
    moved = (f"0.04초(1프레임) 안에 12마리가 넘는 유닛을 여러 묶음으로 나눠 같은 곳에 보낸 프레임 "
             f"{r.macro_frames}번 ({len(r.moments)}개 장면)")
    if r.macro_frames >= MACRO_FRAMES_STRONG:
        strong.append(moved)
    elif r.macro_frames:
        check.append(moved + " — 렉으로 명령이 몰렸을 수도 있어요")
    if r.multi_building_production:
        strong.append(f"건물 여러 개를 한 번에 선택한 생산 명령 {r.multi_building_production}번 "
                      "(게임에서는 건물을 하나씩만 선택할 수 있어요)")
    if r.peak_apm > PEAK_APM_CHECK:
        check.append(f"1초 최고 APM {r.peak_apm:,} (단축키 하나를 꾹 눌렀을 때 측정값은 약 1,900)")
    if r.burst_frames >= BURST_FRAMES_CHECK:
        check.append(f"0.04초 안에 명령 {BURST_COMMANDS}개 이상이 들어간 프레임 {r.burst_frames}번 "
                     "— 렉으로 명령이 몰렸을 수도 있어요")
    r.verdict = SUSPECT if strong else (CHECK if check else NORMAL)
    r.reasons = strong + check


def analyze(replay: Replay) -> Result:
    minutes = replay.seconds / 60
    by_pid: dict[int, list[Command]] = defaultdict(list)
    for c in replay.commands:
        if c.pid in replay.players:
            by_pid[c.pid].append(c)
    players = sorted(replay.players.values(), key=lambda p: (p.team, p.pid))
    return Result(replay, [_check_player(p, by_pid.get(p.pid, []), minutes) for p in players])

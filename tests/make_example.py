"""Write docs/example.rep: a made-up 3v3 replay for the web page's "예시로 보기" button and screenshots.

Only fake player names. Player2 moves split selections like a macro (매크로 의심),
Player4 has a few bunched frames like lag (확인 필요), everyone else plays normally.

usage: python tests/make_example.py [output path]
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import builder as b  # noqa: E402

FPS = 1000 / 42


def main(out: Path) -> None:
    rng = random.Random(7)
    frames = round(14 * 60 * FPS)
    players = [(0, "Player1", b.PROTOSS, 1), (1, "Player2", b.PROTOSS, 1), (2, "Player3", b.ZERG, 1),
               (3, "Player4", b.PROTOSS, 2), (4, "Player5", b.TERRAN, 2), (5, "Player6", b.PROTOSS, 2)]
    apm = {0: 260, 1: 330, 2: 210, 3: 300, 4: 240, 5: 280}
    cmds: dict[int, list[bytes]] = {}

    def add(f, c):
        cmds.setdefault(f, []).append(c)

    for pid, rate in apm.items():
        for _ in range(rate * 14):
            f = rng.randrange(30, frames)
            r = rng.random()
            if r < 0.5:
                add(f, b.hotkey(pid, 1, rng.randrange(1, 6)))
            elif r < 0.8:
                add(f, b.right_click(pid, rng.randrange(4096), rng.randrange(4096)))
            elif r < 0.9:
                add(f, b.select(pid, [rng.randrange(200, 400)]))
            else:  # click one gateway, then train
                add(f, b.select(pid, [rng.randrange(900, 920)]))
                add(f, b.train(pid))

    # Player2: workers 0..59 build once, then get pulled in 12-unit chunks inside single frames
    for i in range(6):
        add(100 + i, b.select(1, [i * 10]))
        add(100 + i, b.build(1))
    for start, units in ((int(6 * 60 * FPS), 36), (int(9 * 60 * FPS), 48), (int(12 * 60 * FPS), 60)):
        for k in range(6):
            f = start + 4 * k
            for g in range(units // 12):
                add(f, b.select(1, range(g * 12, g * 12 + 12)))
                add(f, b.right_click(1, 60, 2300))
    # ... and an army of 17 moved the same way
    for k in range(8):
        f = int(7 * 60 * FPS) + 4 * k
        add(f, b.select(1, range(500, 512)))
        add(f, b.attack_move(1, 2100, 3000))
        add(f, b.select(1, range(512, 517)))
        add(f, b.attack_move(1, 2100, 3000))

    # Player4: three frames where two groups of 14 units went out together, as lag can do
    for f in (int(10 * 60 * FPS), int(10 * 60 * FPS) + 30, int(11 * 60 * FPS)):
        add(f, b.select(3, range(600, 612)))
        add(f, b.attack_move(3, 1500, 900))
        add(f, b.select(3, range(612, 614)))
        add(f, b.attack_move(3, 1500, 900))

    b.write_replay(out, frames, players, cmds, map_name="Example Map")
    print("wrote", out)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "docs" / "example.rep")

"""The web page (docs/check.js) must give the same results as the Python checker.

Runs both on the same synthetic replays and compares the JSON and the text report.
Set SC_REPLAY_CHECK_REAL_DIR to a folder of real replays to compare those too (never commit them).
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import builder as b  # noqa: E402
from sc_replay_check.analyze import analyze  # noqa: E402
from sc_replay_check.replay import FPS, ReplayError, read_replay  # noqa: E402
from sc_replay_check.report import to_dict, to_text  # noqa: E402

NODE = shutil.which("node")
ONE_MINUTE = round(60 * FPS)
PLAYERS = [(0, "Alpha", b.PROTOSS, 1), (1, "Beta", b.ZERG, 2)]


def run_web(paths):
    done = subprocess.run([NODE, str(ROOT / "tests" / "web_check.cjs"), *map(str, paths)],
                          capture_output=True, check=True, timeout=300)
    return json.loads(done.stdout.decode("utf-8"))


def run_python(path):
    try:
        result = analyze(read_replay(path))
    except ReplayError as e:
        return {"error": str(e), "kind": "ReplayError"}
    return {"dict": to_dict(result), "text": to_text(result)}


def random_replay(path, seed):
    """Every command type the reader knows, plus macro frames, lag bursts and split blocks."""
    rng = random.Random(seed)
    frames = 5 * ONE_MINUTE
    players = [(0, "Alpha", b.PROTOSS, 1), (1, "한글이름", b.TERRAN, 1), (2, "저그왕".encode("cp949"), b.ZERG, 1),
               (3, "Delta", b.PROTOSS, 2), (5, "Echo", b.ZERG, 2), (4, "Foxtrot", b.TERRAN, 2)]
    cmds = {}

    def add(f, *c):
        cmds.setdefault(f, []).extend(c)

    makers = [
        lambda p: b.select(p, rng.sample(range(200), rng.randint(1, 12))),
        lambda p: b.select(p, rng.sample(range(200), rng.randint(1, 12)), code=0x09),
        lambda p: b.select(p, rng.sample(range(200), rng.randint(1, 4)), code=0x64),
        lambda p: b.select(p, rng.sample(range(200), rng.randint(1, 4)), code=0x0B),
        lambda p: b.hotkey(p, rng.randint(0, 2), rng.randint(0, 9)),
        lambda p: b.right_click(p, rng.randrange(4096), rng.randrange(4096)),
        lambda p: b.attack_move(p, rng.randrange(4096), rng.randrange(4096)),
        lambda p: b.train(p), lambda p: b.morph(p), lambda p: b.build(p), lambda p: b.return_cargo(p),
        lambda p: bytes([p, 0x05]),
    ]
    for pid, *_ in players:
        for _ in range(rng.randint(300, 1500)):
            add(rng.randrange(frames), rng.choice(makers)(pid))
    add(50, b.chat(0, "gl hf"), b.save_game(0, "save1"))
    add(60, b.select(3, range(13)))                         # over the limit
    add(70, bytes([4, 0x99, 1, 2, 3]))                      # unknown command: skips the rest of its block
    for k in range(12):                                     # split-selection macro, workers and army
        f = 3000 + 4 * k
        for g in range(5):
            add(f, b.select(0, range(g * 12, g * 12 + 12)), b.right_click(0, 77, 88))
        add(5000 + 4 * k, b.select(1, range(100, 112)), b.attack_move(1, 5, 5),
            b.select(1, range(112, 120)), b.attack_move(1, 5, 5))
    for f in range(4000, 4400, 20):                         # lag bursts
        add(f, *[b.hotkey(3, 1, 1)] * 7)
    return b.write_replay(path, frames, players, cmds, map_name="(6)랜덤으로만든아주긴맵이름")  # cut mid-character


@unittest.skipUnless(NODE, "node is not installed")
class WebMatchesPython(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def assertSameNumbers(self, py, web, where):
        if isinstance(py, dict):
            self.assertEqual(sorted(py), sorted(web), where)
            for k in py:
                self.assertSameNumbers(py[k], web[k], f"{where}.{k}")
        elif isinstance(py, list):
            self.assertEqual(len(py), len(web), where)
            for i, (a, c) in enumerate(zip(py, web)):
                self.assertSameNumbers(a, c, f"{where}[{i}]")
        elif isinstance(py, float) or isinstance(web, float):
            self.assertAlmostEqual(py, web, delta=0.1001, msg=where)  # rounding of halves may differ
        else:
            self.assertEqual(py, web, where)

    def assertSame(self, paths):
        for path, web in zip(paths, run_web(paths)):
            py = run_python(path)
            with self.subTest(replay=path.name):
                if "error" in py:
                    self.assertEqual(web, py)
                    continue
                self.assertNotIn("error", web, web.get("error"))
                self.assertEqual(web["text"], py["text"])
                self.assertSameNumbers(py["dict"], web["dict"], "result")

    def write(self, name, commands, frames=ONE_MINUTE, players=PLAYERS):
        return b.write_replay(self.dir / name, frames, players, commands)

    def test_cases_from_the_python_tests(self):
        macro = {}
        for k in range(12):
            macro[1000 + 4 * k] = [c for g in range(6)
                                   for c in (b.right_click(0, 277, 237), b.select(0, range(g * 12, g * 12 + 12)))]
        workers = {100: [b.select(0, [3]), b.build(0)], 101: [b.select(0, [4]), b.build(0)]}
        for k in range(10):
            workers[2000 + 4 * k] = [b.select(0, range(12)), b.right_click(0, 9, 9),
                                     b.select(0, range(12, 24)), b.right_click(0, 9, 9)]
            workers[4000 + 4 * k] = [b.select(0, range(100, 112)), b.attack_move(0, 50, 50),
                                     b.select(0, range(112, 124)), b.attack_move(0, 50, 50)]
        paths = [
            self.write("macro.rep", macro),
            self.write("workers.rep", workers, frames=3 * ONE_MINUTE),
            self.write("lag.rep", {500: [b.select(0, range(12)), b.right_click(0, 9, 9),
                                         b.select(0, range(12, 15)), b.right_click(0, 9, 9)]}),
            self.write("hotkey.rep", {100: [b.select(0, [40]), b.hotkey(0, 0, 4)],
                                      101: [b.select(0, [41]), b.hotkey(0, 2, 4)],
                                      200: [b.hotkey(0, 1, 4), b.train(0)]}),
            self.write("nexus_group.rep", {100: [b.select(0, [40]), b.hotkey(0, 0, 1)],
                                           101: [b.select(0, [7]), b.hotkey(0, 2, 1)],
                                           200: [b.hotkey(0, 1, 1), b.train(0, 64)]}),
            self.write("two_gates.rep", {100: [b.select(0, [40, 41])], 101: [b.train(0)]}),
            self.write("carriers.rep", {100: [b.select(0, [50, 51, 52])], 101: [b.train(0, 73)]}),
            self.write("larva.rep", {100: [b.select(0, range(5)), b.morph(0)]}),
            self.write("over.rep", {100: [b.select(0, range(13))]}),
            self.write("repeat.rep", {f: [b.hotkey(0, 1, 1)] * (2 if f % 3 == 0 else 1) for f in range(ONE_MINUTE)}),
            self.write("empty.rep", {}),
        ]
        self.assertSame(paths)

    def test_random_replays(self):
        self.assertSame([random_replay(self.dir / f"random{seed}.rep", seed) for seed in range(3)])

    def test_files_that_are_not_replays(self):
        garbage = self.dir / "garbage.rep"
        garbage.write_bytes(b"not a replay at all")
        old = b.write_replay(self.dir / "old.rep", 100, PLAYERS, {}, replay_id=b"reRS")
        self.assertSame([garbage, old])

    @unittest.skipUnless(os.environ.get("SC_REPLAY_CHECK_REAL_DIR"), "SC_REPLAY_CHECK_REAL_DIR is not set")
    def test_real_replays(self):
        paths = sorted(Path(os.environ["SC_REPLAY_CHECK_REAL_DIR"]).rglob("*.rep"))
        self.assertTrue(paths)
        self.assertSame(paths)


if __name__ == "__main__":
    unittest.main()

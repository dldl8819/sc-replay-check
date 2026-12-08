import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import builder as b  # noqa: E402
from sc_replay_check import cli  # noqa: E402
from sc_replay_check.analyze import CHECK, NORMAL, SUSPECT, analyze  # noqa: E402
from sc_replay_check.replay import FPS, ReplayError, read_replay  # noqa: E402
from sc_replay_check.report import to_text  # noqa: E402

ONE_MINUTE = round(60 * FPS)
PLAYERS = [(0, "Alpha", b.PROTOSS, 1), (1, "Beta", b.ZERG, 2)]


class ReplayTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, commands, frames=ONE_MINUTE, players=PLAYERS):
        path = b.write_replay(Path(self.tmp.name) / "t.rep", frames, players, commands)
        return analyze(read_replay(path))

    def player(self, result, name="Alpha"):
        return next(r for r in result.players if r.player.name == name)


class ReadTests(ReplayTestCase):
    def test_reads_players_and_commands(self):
        path = b.write_replay(Path(self.tmp.name) / "t.rep", 500, PLAYERS, {
            10: [b.select(0, [5, 6]), b.right_click(0, 100, 200)],
            11: [b.hotkey(1, 1, 3)],
        })
        rep = read_replay(path)
        self.assertEqual(rep.frames, 500)
        self.assertEqual(rep.map_name, "Test Map")
        self.assertEqual([(p.name, p.race, p.team) for p in rep.players.values()],
                         [("Alpha", "P", 1), ("Beta", "Z", 2)])
        sel, rc, hk = rep.commands
        self.assertEqual((sel.name, sel.tags), ("Select", (5, 6)))
        self.assertEqual((rc.name, rc.x, rc.y, rc.frame), ("RightClick", 100, 200, 10))
        self.assertEqual((hk.pid, hk.hotkey, hk.group), (1, 1, 3))

    def test_frame_split_over_several_blocks(self):
        cmds = []
        for g in range(6):
            cmds += [b.select(0, range(g * 12, g * 12 + 12)), b.right_click(0, 50, 60)]
        rep = read_replay(b.write_replay(Path(self.tmp.name) / "t.rep", 100, PLAYERS, {7: cmds}))
        self.assertEqual(len(rep.commands), 12)
        self.assertTrue(all(c.frame == 7 for c in rep.commands))

    def test_map_name_cut_inside_a_character(self):
        name = "(4)빨무테스트맵이름입니다"  # the header keeps 26 bytes: the last character is cut in half
        rep = read_replay(b.write_replay(Path(self.tmp.name) / "t.rep", 100, PLAYERS, {}, map_name=name))
        self.assertEqual(rep.map_name, name.encode()[:26].decode("utf-8", "ignore"))
        self.assertEqual(rep.map_name, "(4)빨무테스트맵이")

    def test_old_format_is_rejected(self):
        path = b.write_replay(Path(self.tmp.name) / "t.rep", 100, PLAYERS, {}, replay_id=b"reRS")
        with self.assertRaisesRegex(ReplayError, "옛 형식"):
            read_replay(path)

    def test_other_file_is_rejected(self):
        path = Path(self.tmp.name) / "t.rep"
        path.write_bytes(b"not a replay at all")
        with self.assertRaises(ReplayError):
            read_replay(path)


class VerdictTests(ReplayTestCase):
    def test_apm_counts_commands_per_game_minute(self):
        result = self.check({f: [b.hotkey(0, 1, 1)] for f in range(0, 600)})
        self.assertEqual(self.player(result).apm, 600)

    def test_holding_a_hotkey_down_stays_normal(self):
        # Windows key repeat: about 30 inputs a second, 1-2 per frame (measured peak 1,905)
        cmds = {f: [b.hotkey(0, 1, 1)] * (2 if f % 3 == 0 else 1) for f in range(ONE_MINUTE)}
        r = self.player(self.check(cmds))
        self.assertEqual(r.peak_apm, 1905)
        self.assertEqual(r.verdict, NORMAL)

    def test_split_selection_macro_is_flagged(self):
        # 2026-11-21 case: six 12-unit selections sent to one point inside one frame, every 4 frames
        cmds = {}
        for k in range(12):
            frame = 1000 + 4 * k
            cmds[frame] = []
            for g in range(6):
                cmds[frame] += [b.right_click(0, 277, 237), b.select(0, range(g * 12, g * 12 + 12))]
        r = self.player(self.check(cmds))
        self.assertEqual(r.verdict, SUSPECT)
        self.assertEqual(r.macro_frames, 12)
        self.assertEqual(len(r.moments), 1)
        self.assertEqual((r.moments[0].groups, r.moments[0].units), (6, 72))
        self.assertGreater(r.peak_apm, 4000)

    def test_one_lag_burst_only_asks_for_a_check(self):
        cmds = {500: [b.select(0, range(12)), b.right_click(0, 9, 9),
                      b.select(0, range(12, 15)), b.right_click(0, 9, 9)]}
        r = self.player(self.check(cmds))
        self.assertEqual(r.macro_frames, 1)
        self.assertEqual(r.verdict, CHECK)

    def test_twelve_units_in_one_frame_is_not_over_the_limit(self):
        cmds = {500: [b.select(0, range(6)), b.right_click(0, 9, 9),
                      b.select(0, range(6, 12)), b.right_click(0, 9, 9)]}
        self.assertEqual(self.player(self.check(cmds)).macro_frames, 0)

    def test_moved_units_that_built_are_workers(self):
        cmds = {100: [b.select(0, [3]), b.build(0)], 101: [b.select(0, [4]), b.build(0)]}
        for k in range(10):  # workers 0..23, then an army 100..123
            cmds[2000 + 4 * k] = [b.select(0, range(12)), b.right_click(0, 9, 9),
                                  b.select(0, range(12, 24)), b.right_click(0, 9, 9)]
            cmds[4000 + 4 * k] = [b.select(0, range(100, 112)), b.attack_move(0, 50, 50),
                                  b.select(0, range(112, 124)), b.attack_move(0, 50, 50)]
        r = self.player(self.check(cmds, frames=3 * ONE_MINUTE))
        self.assertEqual([m.kind for m in r.moments], ["일꾼", "병력으로 보임"])
        self.assertEqual(r.moments[0].known_workers, 2)

    def test_production_from_two_buildings_at_once_is_flagged(self):
        r = self.player(self.check({100: [b.select(0, [40, 41])], 101: [b.train(0)]}))
        self.assertEqual(r.multi_building_production, 1)
        self.assertEqual(r.verdict, SUSPECT)

    def test_production_one_building_at_a_time_is_normal(self):
        cmds = {100 + 3 * i: [b.select(0, [40 + i]), b.train(0)] for i in range(10)}
        r = self.player(self.check(cmds))
        self.assertEqual((r.production, r.multi_building_production, r.verdict), (10, 0, NORMAL))

    def test_training_from_a_recalled_hotkey_group_is_not_counted(self):
        # real replays: a Nexus on 1, a probe added with Shift+1, then "1, P" keeps training probes
        cmds = {100: [b.select(0, [40]), b.hotkey(0, 0, 1)], 101: [b.select(0, [7]), b.hotkey(0, 2, 1)],
                200: [b.hotkey(0, 1, 1), b.train(0, 64)]}
        r = self.player(self.check(cmds))
        self.assertEqual((r.production, r.multi_building_production, r.verdict), (1, 0, NORMAL))

    def test_interceptors_from_several_carriers_are_normal(self):
        r = self.player(self.check({100: [b.select(0, [50, 51, 52])], 101: [b.train(0, 73)]}))
        self.assertEqual((r.multi_building_production, r.verdict), (0, NORMAL))

    def test_morphing_many_larvae_at_once_is_normal(self):
        r = self.player(self.check({100: [b.select(0, range(5)), b.morph(0)]}))
        self.assertEqual(r.verdict, NORMAL)

    def test_selecting_more_than_twelve_is_flagged(self):
        r = self.player(self.check({100: [b.select(0, range(13))]}))
        self.assertEqual((r.over_limit_selects, r.verdict), (1, SUSPECT))


class OutputTests(ReplayTestCase):
    def macro_replay(self):
        cmds = {}
        for k in range(10):
            cmds[600 + 4 * k] = [b.select(0, range(12)), b.right_click(0, 9, 9),
                                 b.select(0, range(12, 24)), b.right_click(0, 9, 9)]
        return b.write_replay(Path(self.tmp.name) / "t.rep", ONE_MINUTE, PLAYERS, cmds)

    def test_text_report_lists_the_moments(self):
        text = to_text(analyze(read_replay(self.macro_replay())))
        self.assertIn("[매크로 의심] Alpha", text)
        self.assertIn("00:25~00:26  2묶음 24마리  병력으로 보임", text)
        self.assertNotIn("[정상] Beta", text)

    def test_cli_json(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(self.macro_replay()), "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual([p["verdict"] for p in data["players"]], [SUSPECT, NORMAL])
        self.assertEqual(data["players"][0]["macro_move_frames"], 10)


if __name__ == "__main__":
    unittest.main()

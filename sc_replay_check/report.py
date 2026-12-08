"""Text and JSON forms of an analysis result."""

from __future__ import annotations

from .analyze import NORMAL, Result, game_time


def summary_rows(result: Result) -> list[tuple]:
    return [(r.player.name, r.player.team, r.player.race, r.apm, r.peak_apm, r.macro_frames, r.verdict)
            for r in result.players]


def player_text(r) -> str:
    lines = [f"[{r.verdict}] {r.player.name}"]
    lines += [f"  - {x}" for x in r.reasons] or ["  - 사람 손으로 불가능한 입력은 보이지 않아요"]
    lines.append(f"  APM {r.apm} · 1초 최고 APM {r.peak_apm:,} · 한 프레임 최대 명령 {r.max_per_frame}개 · "
                 f"생산 명령 {r.production}개")
    if r.moments:
        lines.append("  장면 (게임 시간, 영상에서는 게임 화면이 뜬 시점부터 같은 시간):")
        for m in r.moments:
            a, b = game_time(m.start), game_time(m.end)
            span = a if a == b else f"{a}~{b}"
            lines.append(f"    {span:11}  {m.groups}묶음 {m.units}마리  {m.kind}  ({m.frames}프레임)")
    return "\n".join(lines)


def to_text(result: Result) -> str:
    rep = result.replay
    head = [f"리플: {rep.path.name}",
            f"맵: {rep.map_name} · 게임 시간 {game_time(rep.seconds)}"
            + (f" · 시작 {rep.started:%Y-%m-%d %H:%M}" if rep.started else ""), ""]
    table = [f"{'선수':<16}{'팀':>2} {'종족':>2} {'APM':>5} {'1초 최고':>8} {'12마리 초과 동시 이동':>12}  판정"]
    for name, team, race, apm, peak, macro, verdict in summary_rows(result):
        table.append(f"{name:<16}{team:>2} {race:>3} {apm:>6} {peak:>9,} {macro:>12}번  {verdict}")
    flagged = [r for r in result.players if r.verdict != NORMAL]
    body = [player_text(r) for r in flagged] or ["모든 선수가 정상이에요."]
    foot = ["",
            "※ 리플에는 각 선수가 보낸 명령만 남아요. 어떤 프로그램을 썼는지, 본인이 일부러 켰는지는 알 수 없어요.",
            "※ '병력으로 보임'은 추정이에요. 리플에 유닛 종류가 직접 기록되지 않아서, 건물을 짓거나 자원을 나른 적이 없는 유닛을 병력으로 봐요."]
    return "\n".join(head + table + [""] + body + foot)


def to_dict(result: Result) -> dict:
    rep = result.replay
    return {
        "replay": rep.path.name,
        "map": rep.map_name,
        "game_seconds": round(rep.seconds, 1),
        "started": rep.started.isoformat() if rep.started else None,
        "players": [{
            "name": r.player.name, "team": r.player.team, "race": r.player.race,
            "verdict": r.verdict, "reasons": r.reasons,
            "commands": r.commands, "apm": r.apm, "peak_apm_1s": r.peak_apm,
            "max_commands_per_frame": r.max_per_frame, "burst_frames": r.burst_frames,
            "over_limit_selects": r.over_limit_selects, "macro_move_frames": r.macro_frames,
            "multi_building_production": r.multi_building_production, "production": r.production,
            "moments": [{"start": round(m.start, 2), "end": round(m.end, 2), "frames": m.frames,
                         "groups": m.groups, "units": m.units, "kind": m.kind,
                         "known_workers": m.known_workers, "attack_orders": m.attack_orders}
                        for m in r.moments],
        } for r in result.players],
    }

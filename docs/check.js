/* SC 리플 체크 for the browser: the same replay reader and checks as the Python package.
 *
 * Keep this file in step with sc_replay_check/replay.py, analyze.py and report.py.
 * tests/test_web.py runs both on the same replays and fails if the results differ.
 *
 * Exposes window.SCReplayCheck = { readReplay, analyze, toText, toDict, ... }.
 * Everything runs locally: nothing here sends a replay anywhere.
 */
(function (root) {
  "use strict";

  // ---- replay.py ---------------------------------------------------------

  const FPS = 1000 / 42; // game frames per second at "fastest" speed

  // parameter sizes of fixed-size commands (BW 1.16 plus the SC:R 1.21 additions)
  const FIXED = {
    0x05: 0, 0x08: 0, 0x0C: 7, 0x0D: 2, 0x0E: 4, 0x0F: 1, 0x10: 0, 0x11: 0, 0x12: 4,
    0x13: 2, 0x14: 9, 0x15: 10, 0x18: 0, 0x19: 0, 0x1A: 1, 0x1B: 0, 0x1C: 0, 0x1D: 0,
    0x1E: 1, 0x1F: 2, 0x20: 2, 0x21: 1, 0x22: 1, 0x23: 2, 0x25: 1, 0x26: 1, 0x27: 0,
    0x28: 1, 0x29: 2, 0x2A: 0, 0x2B: 1, 0x2C: 1, 0x2D: 1, 0x2E: 0, 0x2F: 4, 0x30: 1,
    0x31: 0, 0x32: 1, 0x33: 0, 0x34: 0, 0x35: 2, 0x36: 0, 0x37: 6, 0x38: 0, 0x39: 0,
    0x3A: 1, 0x3B: 1, 0x3C: 0, 0x3D: 1, 0x3E: 5, 0x3F: 7, 0x40: 17, 0x41: 2, 0x42: 1,
    0x43: 1, 0x44: 2, 0x45: 2, 0x48: 12, 0x54: 0, 0x55: 1, 0x56: 9, 0x57: 1, 0x58: 4,
    0x5A: 0, 0x5B: 0, 0x5C: 81, 0x60: 11, 0x61: 12, 0x62: 4,
  };
  // selection commands: name and bytes per unit
  const SELECTS = {
    0x09: ["Select", 2], 0x0A: ["SelectAdd", 2], 0x0B: ["SelectRemove", 2],
    0x63: ["Select", 4], 0x64: ["SelectAdd", 4], 0x65: ["SelectRemove", 4],
  };
  const NAMES = {
    0x05: "KeepAlive", 0x0C: "Build", 0x13: "Hotkey", 0x14: "RightClick", 0x15: "TargetedOrder",
    0x1A: "Stop", 0x1E: "ReturnCargo", 0x1F: "Train", 0x20: "CancelTrain", 0x21: "Cloak",
    0x23: "UnitMorph", 0x28: "UnloadAll", 0x2A: "MergeArchon", 0x2B: "Hold", 0x30: "Tech",
    0x32: "Upgrade", 0x35: "BuildingMorph", 0x37: "Sync", 0x57: "LeaveGame",
    0x58: "MinimapPing", 0x5A: "MergeDarkArchon", 0x5C: "Chat", 0x60: "RightClick",
    0x61: "TargetedOrder", 0x62: "Unload",
  };
  const RACES = { 0: "Z", 1: "T", 2: "P" };
  const HOTKEY_ASSIGN = 0, HOTKEY_RECALL = 1, HOTKEY_ADD = 2;

  class ReplayError extends Error {
    constructor(message) {
      super(message);
      this.name = "ReplayError";
    }
  }

  function view(bytes) {
    return new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }

  async function inflate(bytes) {
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  class Reader {
    constructor(bytes) {
      this.d = bytes;
      this.v = view(bytes);
      this.p = 0;
    }

    u32() {
      if (this.p + 4 > this.d.length) throw new ReplayError("파일이 중간에 끝났어요");
      const x = this.v.getUint32(this.p, true);
      this.p += 4;
      return x;
    }

    take(n) {
      if (this.p + n > this.d.length) throw new ReplayError("파일이 중간에 끝났어요");
      const x = this.d.subarray(this.p, this.p + n);
      this.p += n;
      return x;
    }

    async section(size) {
      this.u32(); // checksum
      const chunks = this.u32();
      const parts = [];
      let have = 0;
      for (let i = 0; i < chunks; i++) {
        const n = this.u32();
        const raw = this.take(n);
        const expect = Math.min(size - have, 8192);
        let part = raw;
        if (n < expect) {
          try {
            part = await inflate(raw);
          } catch (e) {
            throw new ReplayError("압축을 풀 수 없어요 (옛 버전 리플은 지원하지 않아요)");
          }
        }
        parts.push(part);
        have += part.length;
      }
      if (have < size) throw new ReplayError("리플 구간이 짧아요");
      const out = new Uint8Array(size);
      let o = 0;
      for (const part of parts) {
        const k = Math.min(part.length, size - o);
        out.set(part.subarray(0, k), o);
        o += k;
        if (o >= size) break;
      }
      return out;
    }
  }

  // fixed-size fields can end in the middle of a UTF-8 character: drop that broken tail
  function cutUtf8(b) {
    for (let i = b.length - 1; i >= Math.max(b.length - 3, 0); i--) {
      if (b[i] < 0x80) return b;
      if (b[i] >= 0xC0) {
        const need = b[i] < 0xE0 ? 2 : b[i] < 0xF0 ? 3 : 4;
        return b.length - i < need ? b.subarray(0, i) : b;
      }
    }
    return b;
  }

  function text(bytes) {
    const zero = bytes.indexOf(0);
    const b = zero < 0 ? bytes : bytes.subarray(0, zero);
    // euc-kr is decoded as cp949 by every browser
    for (const [data, enc] of [[b, "utf-8"], [cutUtf8(b), "utf-8"], [b, "euc-kr"]]) {
      try {
        return new TextDecoder(enc, { fatal: true, ignoreBOM: true }).decode(data);
      } catch (e) { /* try the next one */ }
    }
    return new TextDecoder("utf-8", { ignoreBOM: true }).decode(b);
  }

  function hex(t) {
    return "0x" + t.toString(16).toUpperCase().padStart(2, "0");
  }

  function parseCommands(d) {
    const v = view(d);
    const out = [];
    const unknown = {};
    let p = 0;
    while (p + 5 <= d.length) {
      const frame = v.getUint32(p, true);
      const size = d[p + 4];
      p += 5;
      const end = Math.min(p + size, d.length);
      while (p + 2 <= end) {
        const pid = d[p], t = d[p + 1];
        let q = p + 2;
        const c = {
          frame, pid, type: t, name: "", tags: [], x: null, y: null,
          targetType: null, order: null, hotkey: null, group: null, unit: null,
        };
        if (t in SELECTS) {
          const [name, width] = SELECTS[t];
          const cnt = d[q];
          for (let k = 0; k < cnt; k++) c.tags.push(v.getUint16(q + 1 + k * width, true));
          c.name = name;
          out.push(c);
          q += 1 + cnt * width;
        } else if (t === 0x06 || t === 0x07) { // save / load game: 4 bytes + text
          const zero = d.indexOf(0, q + 4);
          if (zero < 0) throw new ReplayError("리플 내용이 깨져 있어요");
          q = zero + 1;
          c.name = "SaveLoad";
          out.push(c);
        } else if (t in FIXED) {
          c.name = t in NAMES ? NAMES[t] : hex(t);
          if (t === 0x13) {
            c.hotkey = d[q];
            c.group = d[q + 1];
          } else if (t === 0x14 || t === 0x60) {
            c.x = v.getUint16(q, true);
            c.y = v.getUint16(q + 2, true);
            c.targetType = v.getUint16(q + (t === 0x14 ? 6 : 8), true);
          } else if (t === 0x15 || t === 0x61) {
            c.x = v.getUint16(q, true);
            c.y = v.getUint16(q + 2, true);
            c.targetType = v.getUint16(q + (t === 0x15 ? 6 : 8), true);
            c.order = d[q + (t === 0x15 ? 8 : 10)];
          } else if (t === 0x1F || t === 0x23) {
            c.unit = v.getUint16(q, true);
          }
          out.push(c);
          q += FIXED[t];
        } else { // unknown command: the block size still tells where the frame ends
          unknown[t] = (unknown[t] || 0) + 1;
          q = end;
        }
        p = q;
      }
      p = end;
    }
    return { commands: out, unknown };
  }

  /** Read a replay from its bytes (Uint8Array or ArrayBuffer). `name` is the file name. */
  async function readReplay(input, name) {
    const bytes = input instanceof ArrayBuffer
      ? new Uint8Array(input)
      : new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
    try {
      const r = new Reader(bytes);
      const rid = String.fromCharCode(...(await r.section(4)));
      if (rid === "reRS") {
        throw new ReplayError("옛 형식 리플이에요. 스타크래프트 리마스터 1.21 이후 리플만 읽을 수 있어요");
      }
      if (rid !== "seRS") throw new ReplayError("스타크래프트 리플 파일이 아니에요");
      r.u32(); // offset of the SC:R extension sections
      const hdr = await r.section(0x279);
      const cmdLen = view(await r.section(4)).getUint32(0, true);
      const cmds = cmdLen ? await r.section(cmdLen) : new Uint8Array(0);

      const hv = view(hdr);
      const frames = hv.getUint32(1, true);
      const stamp = hv.getUint32(8, true);
      const players = new Map();
      for (let i = 0; i < 12; i++) {
        const o = 0xA1 + i * 36;
        const pid = hdr[o + 4], ptype = hdr[o + 8], race = hdr[o + 9], team = hdr[o + 10];
        const pname = text(hdr.subarray(o + 11, o + 36));
        if (ptype === 2 && pname) { // human players only (1 = computer)
          players.set(pid, { pid, name: pname, race: race in RACES ? RACES[race] : "?", team });
        }
      }
      const { commands, unknown } = parseCommands(cmds);
      return {
        name, frames, seconds: frames / FPS,
        started: stamp ? new Date(stamp * 1000) : null,
        mapName: text(hdr.subarray(0x61, 0x61 + 26)),
        players, commands, unknown,
      };
    } catch (e) {
      if (e instanceof ReplayError) throw e;
      throw new ReplayError("리플 내용이 깨져 있어요");
    }
  }

  // ---- analyze.py --------------------------------------------------------

  const SELECT_LIMIT = 12;        // the game selects at most 12 units at once
  const MACRO_FRAMES_STRONG = 10; // this many multi-group frames over the limit = macro
  const PEAK_APM_CHECK = 2500;    // holding one hotkey down measured ~1,900 (Windows max key repeat)
  const BURST_COMMANDS = 6;       // commands inside one frame (1/24 s) that count as a burst
  const BURST_FRAMES_CHECK = 10;
  const MOMENT_GAP = 48;          // frames (2 s) between two separate macro moments
  const MOVES = new Set(["RightClick", "TargetedOrder"]);
  const ONE_BUILDING = new Set(["Train", "Tech", "Upgrade", "BuildingMorph"]); // larva morphs may be grouped legally
  const PRODUCTION = new Set([...ONE_BUILDING, "UnitMorph"]);
  const MADE_BY_UNITS = new Set([73, 85]); // interceptor, scarab: carriers and reavers may be selected together

  const NORMAL = "정상", CHECK = "확인 필요", SUSPECT = "매크로 의심";

  /** Python's round(): halves go to the even neighbour. */
  function pyRound(x) {
    const f = Math.floor(x);
    const d = x - f;
    if (d > 0.5) return f + 1;
    if (d < 0.5) return f;
    return f % 2 === 0 ? f : f + 1;
  }

  function roundTo(x, digits) {
    const k = 10 ** digits;
    return pyRound(x * k) / k;
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function gameTime(seconds) {
    const s = Math.trunc(seconds);
    return `${pad2(Math.floor(s / 60))}:${pad2(s % 60)}`;
  }

  function thousands(n) {
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  function momentKind(m) {
    if (m.knownWorkers === 0) return "병력으로 보임";
    return m.attackOrders ? "일꾼 + 공격 명령" : "일꾼";
  }

  function peakApm(frames) {
    const window = pyRound(FPS); // one second
    let best = 0, j = 0;
    for (let i = 0; i < frames.length; i++) {
      while (frames[i] - frames[j] >= window) j++;
      best = Math.max(best, i - j + 1);
    }
    return pyRound(best * 60 * FPS / window);
  }

  function checkPlayer(player, cmds, minutes) {
    const byFrame = new Map();
    for (const c of cmds) {
      if (!byFrame.has(c.frame)) byFrame.set(c.frame, []);
      byFrame.get(c.frame).push(c);
    }

    // follow the selection (selects and hotkeys) to see what each command applied to
    let sel = [];
    let clicked = true; // the selection came from clicking (Select), not from recalling a hotkey group
    const groups = new Map();
    const workers = new Set();
    let over = 0, multiProd = 0, production = 0;
    for (const c of cmds) {
      if (c.name === "Select") {
        sel = c.tags.slice();
        clicked = true;
        if (c.tags.length > SELECT_LIMIT) over++;
      } else if (c.name === "SelectAdd") {
        if (c.tags.length > SELECT_LIMIT) over++;
        if (sel !== null) {
          const base = sel;
          sel = base.concat(c.tags.filter((t) => !base.includes(t)));
        }
      } else if (c.name === "SelectRemove") {
        if (sel !== null) sel = sel.filter((t) => !c.tags.includes(t));
      } else if (c.name === "Hotkey") {
        if (c.hotkey === HOTKEY_ASSIGN) {
          groups.set(c.group, sel !== null ? sel.slice() : []);
        } else if (c.hotkey === HOTKEY_ADD && sel !== null) {
          if (!groups.has(c.group)) groups.set(c.group, []);
          const g = groups.get(c.group);
          const add = sel.filter((t) => !g.includes(t));
          g.push(...add);
        } else if (c.hotkey === HOTKEY_RECALL) {
          sel = groups.has(c.group) ? groups.get(c.group).slice() : null;
          clicked = false;
        }
      } else if ((c.name === "Build" || c.name === "ReturnCargo") && sel && sel.length) {
        for (const t of sel) workers.add(t);
      }
      if (PRODUCTION.has(c.name)) {
        production++;
        // Only selections made by clicking count here. Real replays add workers to a Nexus's
        // hotkey group (Shift+number) and keep training from that group, so a tracked group
        // holding several units does not mean the game had several buildings selected.
        if (ONE_BUILDING.has(c.name) && !MADE_BY_UNITS.has(c.unit) && clicked
            && sel !== null && sel.length >= 2) multiProd++;
      }
    }

    // several selections sent to one point inside one frame, more units than one selection holds
    const macro = [];
    for (const f of [...byFrame.keys()].sort((a, b) => a - b)) {
      const l = byFrame.get(f);
      const sels = l.filter((c) => c.name === "Select");
      const moves = l.filter((c) => MOVES.has(c.name));
      if (sels.length < 2 || moves.length < 2) continue;
      const units = sels.flatMap((s) => s.tags);
      const unique = new Set(units);
      const points = new Set(moves.map((m) => `${m.x},${m.y}`));
      if (units.length > SELECT_LIMIT && units.length === unique.size && points.size === 1) {
        const attacks = moves.filter((m) => m.name === "TargetedOrder").length;
        macro.push({ frame: f, groups: sels.length, units: unique, attacks });
      }
    }

    const moments = [];
    let run = [];
    const flush = () => {
      const union = new Set();
      for (const r of run) for (const t of r.units) union.add(t);
      let known = 0;
      for (const t of union) if (workers.has(t)) known++;
      moments.push({
        start: run[0].frame / FPS, end: run[run.length - 1].frame / FPS, frames: run.length,
        groups: Math.max(...run.map((r) => r.groups)),
        units: Math.max(...run.map((r) => r.units.size)),
        knownWorkers: known,
        attackOrders: run.reduce((s, r) => s + r.attacks, 0),
      });
      run = [];
    };
    for (const item of macro) {
      if (run.length && item.frame - run[run.length - 1].frame > MOMENT_GAP) flush();
      run.push(item);
    }
    if (run.length) flush();
    for (const m of moments) m.kind = momentKind(m);

    const frames = cmds.map((c) => c.frame);
    const perFrame = [...byFrame.values()].map((l) => l.length);
    const r = {
      player, commands: cmds.length,
      apm: minutes > 0 ? pyRound(cmds.length / minutes) : 0,
      peakApm: frames.length ? peakApm(frames) : 0,
      maxPerFrame: perFrame.reduce((a, n) => Math.max(a, n), 0),
      burstFrames: perFrame.filter((n) => n >= BURST_COMMANDS).length,
      overLimitSelects: over, macroFrames: macro.length,
      multiBuildingProduction: multiProd, production, moments,
      verdict: NORMAL, reasons: [],
    };
    judge(r);
    return r;
  }

  function judge(r) {
    const strong = [], check = [];
    if (r.overLimitSelects) {
      strong.push(`한 번에 13마리 이상을 선택한 명령 ${r.overLimitSelects}번 (게임에서는 12마리가 한계)`);
    }
    const moved = "0.04초(1프레임) 안에 12마리가 넘는 유닛을 여러 묶음으로 나눠 같은 곳에 보낸 프레임 "
      + `${r.macroFrames}번 (${r.moments.length}개 장면)`;
    if (r.macroFrames >= MACRO_FRAMES_STRONG) strong.push(moved);
    else if (r.macroFrames) check.push(moved + " — 렉으로 명령이 몰렸을 수도 있어요");
    if (r.multiBuildingProduction) {
      strong.push(`건물 여러 개를 한 번에 선택한 생산 명령 ${r.multiBuildingProduction}번 `
        + "(게임에서는 건물을 하나씩만 선택할 수 있어요)");
    }
    if (r.peakApm > PEAK_APM_CHECK) {
      check.push(`1초 최고 APM ${thousands(r.peakApm)} (단축키 하나를 꾹 눌렀을 때 측정값은 약 1,900)`);
    }
    if (r.burstFrames >= BURST_FRAMES_CHECK) {
      check.push(`0.04초 안에 명령 ${BURST_COMMANDS}개 이상이 들어간 프레임 ${r.burstFrames}번 `
        + "— 렉으로 명령이 몰렸을 수도 있어요");
    }
    r.verdict = strong.length ? SUSPECT : (check.length ? CHECK : NORMAL);
    r.reasons = strong.concat(check);
  }

  function analyze(replay) {
    const minutes = replay.seconds / 60;
    const byPid = new Map();
    for (const c of replay.commands) {
      if (!replay.players.has(c.pid)) continue;
      if (!byPid.has(c.pid)) byPid.set(c.pid, []);
      byPid.get(c.pid).push(c);
    }
    const players = [...replay.players.values()].sort((a, b) => a.team - b.team || a.pid - b.pid);
    return { replay, players: players.map((p) => checkPlayer(p, byPid.get(p.pid) || [], minutes)) };
  }

  // ---- report.py ---------------------------------------------------------

  function formatStarted(d) {
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  function isoStarted(d) {
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T`
      + `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  }

  function playerText(r) {
    const lines = [`[${r.verdict}] ${r.player.name}`];
    if (r.reasons.length) lines.push(...r.reasons.map((x) => `  - ${x}`));
    else lines.push("  - 사람 손으로 불가능한 입력은 보이지 않아요");
    lines.push(`  APM ${r.apm} · 1초 최고 APM ${thousands(r.peakApm)} · 한 프레임 최대 명령 ${r.maxPerFrame}개 · `
      + `생산 명령 ${r.production}개`);
    if (r.moments.length) {
      lines.push("  장면 (게임 시간, 영상에서는 게임 화면이 뜬 시점부터 같은 시간):");
      for (const m of r.moments) {
        const a = gameTime(m.start), b = gameTime(m.end);
        const span = a === b ? a : `${a}~${b}`;
        lines.push(`    ${span.padEnd(11)}  ${m.groups}묶음 ${m.units}마리  ${m.kind}  (${m.frames}프레임)`);
      }
    }
    return lines.join("\n");
  }

  function toText(result) {
    const rep = result.replay;
    const head = [`리플: ${rep.name}`,
      `맵: ${rep.mapName} · 게임 시간 ${gameTime(rep.seconds)}`
        + (rep.started ? ` · 시작 ${formatStarted(rep.started)}` : ""), ""];
    const table = ["선수".padEnd(16) + "팀".padStart(2) + " " + "종족".padStart(2) + " " + "APM".padStart(5) + " "
      + "1초 최고".padStart(8) + " " + "12마리 초과 동시 이동".padStart(12) + "  판정"];
    for (const r of result.players) {
      const p = r.player;
      table.push(p.name.padEnd(16) + String(p.team).padStart(2) + " " + p.race.padStart(3) + " "
        + String(r.apm).padStart(6) + " " + thousands(r.peakApm).padStart(9) + " "
        + String(r.macroFrames).padStart(12) + "번  " + r.verdict);
    }
    const flagged = result.players.filter((r) => r.verdict !== NORMAL);
    const body = flagged.length ? flagged.map(playerText) : ["모든 선수가 정상이에요."];
    const foot = ["",
      "※ 리플에는 각 선수가 보낸 명령만 남아요. 어떤 프로그램을 썼는지, 본인이 일부러 켰는지는 알 수 없어요.",
      "※ '병력으로 보임'은 추정이에요. 리플에 유닛 종류가 직접 기록되지 않아서, 건물을 짓거나 자원을 나른 적이 없는 유닛을 병력으로 봐요."];
    return head.concat(table, [""], body, foot).join("\n");
  }

  function toDict(result) {
    const rep = result.replay;
    return {
      replay: rep.name,
      map: rep.mapName,
      game_seconds: roundTo(rep.seconds, 1),
      started: rep.started ? isoStarted(rep.started) : null,
      players: result.players.map((r) => ({
        name: r.player.name, team: r.player.team, race: r.player.race,
        verdict: r.verdict, reasons: r.reasons,
        commands: r.commands, apm: r.apm, peak_apm_1s: r.peakApm,
        max_commands_per_frame: r.maxPerFrame, burst_frames: r.burstFrames,
        over_limit_selects: r.overLimitSelects, macro_move_frames: r.macroFrames,
        multi_building_production: r.multiBuildingProduction, production: r.production,
        moments: r.moments.map((m) => ({
          start: roundTo(m.start, 2), end: roundTo(m.end, 2), frames: m.frames,
          groups: m.groups, units: m.units, kind: m.kind,
          known_workers: m.knownWorkers, attack_orders: m.attackOrders,
        })),
      })),
    };
  }

  root.SCReplayCheck = {
    FPS, NORMAL, CHECK, SUSPECT, ReplayError,
    readReplay, analyze, toText, toDict, playerText, gameTime, thousands,
  };
})(typeof window !== "undefined" ? window : globalThis);

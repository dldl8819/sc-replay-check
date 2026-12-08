"""Command line: python -m sc_replay_check.cli <replay.rep> [--json]"""

from __future__ import annotations

import argparse
import json
import sys

from .analyze import analyze
from .replay import ReplayError, read_replay
from .report import to_dict, to_text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sc-replay-check", description="스타크래프트 리마스터 리플에서 매크로 입력을 찾아요")
    ap.add_argument("replays", nargs="+", help=".rep 파일")
    ap.add_argument("--json", action="store_true", help="JSON으로 출력")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out, code = [], 0
    for path in args.replays:
        try:
            result = analyze(read_replay(path))
        except (OSError, ReplayError) as e:
            print(f"{path}: {e}", file=sys.stderr)
            code = 1
            continue
        out.append(to_dict(result) if args.json else to_text(result))
    if args.json:
        print(json.dumps(out if len(out) != 1 else out[0], ensure_ascii=False, indent=1))
    else:
        print("\n\n".join(out))
    return code


if __name__ == "__main__":
    sys.exit(main())

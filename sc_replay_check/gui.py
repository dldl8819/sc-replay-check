"""Windows window: open a replay, see each player's verdict and the moments to check."""

from __future__ import annotations

import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import __version__
from .analyze import CHECK, SUSPECT, Result, analyze
from .replay import ReplayError, read_replay
from .report import player_text, summary_rows, to_text

COLUMNS = ("선수", "팀", "종족", "APM", "1초 최고 APM", "12마리 초과 동시 이동", "판정")
WIDTHS = (170, 40, 50, 60, 100, 150, 100)


def short_name(path: Path) -> str:
    """Auto-saved replay names pad the game title with spaces: squeeze them."""
    return " ".join(path.name.split())


def replay_dirs() -> list[Path]:
    docs = [Path.home() / "Documents"]
    if os.environ.get("OneDrive"):
        docs += [Path(os.environ["OneDrive"]) / "Documents", Path(os.environ["OneDrive"]) / "문서"]
    dirs = [d / "StarCraft" / "Maps" / "Replays" for d in docs]
    return [d for d in dirs if d.is_dir()]


def recent_replays(limit: int = 40) -> list[Path]:
    files: list[Path] = []
    for d in replay_dirs():
        files += d.rglob("*.rep")
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:limit]


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.result: Result | None = None
        self.recent: list[Path] = []
        root.title(f"SC 리플 체크 {__version__}")
        root.geometry("900x640")
        root.minsize(720, 480)
        # Korean renders badly in the default fixed font; Korean Windows lists Malgun Gothic as 맑은 고딕
        families = set(tkfont.families(root))
        self.family = next((f for f in ("Malgun Gothic", "맑은 고딕") if f in families), None)
        if self.family:
            for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkFixedFont", "TkMenuFont"):
                tkfont.nametofont(name, root).configure(family=self.family, size=10)
        style = ttk.Style(root)
        style.configure("Treeview", rowheight=24)

        bar = ttk.Frame(root, padding=(10, 10, 10, 4))
        bar.pack(fill="x")
        ttk.Button(bar, text="리플 열기…", command=self.open_dialog).pack(side="left")
        ttk.Label(bar, text="  최근 리플").pack(side="left")
        self.recent_box = ttk.Combobox(bar, state="readonly", width=48)
        self.recent_box.pack(side="left", padx=6, fill="x", expand=True)
        self.recent_box.bind("<<ComboboxSelected>>", self.open_recent)
        ttk.Button(bar, text="결과 복사", command=self.copy).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="텍스트로 저장…", command=self.save).pack(side="left", padx=(6, 0))

        self.info = ttk.Label(root, text="리플 파일(.rep)을 여세요. 실행 파일 아이콘 위로 리플을 끌어다 놓아도 돼요.",
                              padding=(10, 4))
        self.info.pack(fill="x")

        self.table = ttk.Treeview(root, columns=COLUMNS, show="headings", height=8, selectmode="browse")
        for col, w in zip(COLUMNS, WIDTHS):
            self.table.heading(col, text=col)
            self.table.column(col, width=w, anchor="w" if col == "선수" else "center")
        self.table.tag_configure(SUSPECT, background="#fde2e1")
        self.table.tag_configure(CHECK, background="#fff4d6")
        self.table.pack(fill="x", padx=10)
        self.table.bind("<<TreeviewSelect>>", self.show_player)

        self.detail = ScrolledText(root, wrap="word", height=16, padx=8, pady=6,
                                   font=(self.family, 10) if self.family else None)
        self.detail.pack(fill="both", expand=True, padx=10, pady=10)
        self.set_detail("선수를 고르면 판정 이유와 확인할 장면(게임 시간)이 여기에 나와요.")
        self.refresh_recent()

    def set_detail(self, text: str) -> None:
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def refresh_recent(self) -> None:
        try:
            self.recent = recent_replays()
        except OSError:
            self.recent = []
        self.recent_box["values"] = [
            f"{datetime.fromtimestamp(p.stat().st_mtime):%m-%d %H:%M}  {short_name(p)}" for p in self.recent]

    def open_dialog(self) -> None:
        dirs = replay_dirs()
        path = filedialog.askopenfilename(
            title="리플 열기", initialdir=str(dirs[0]) if dirs else None,
            filetypes=[("스타크래프트 리플", "*.rep"), ("모든 파일", "*.*")])
        if path:
            self.load(Path(path))

    def open_recent(self, _event=None) -> None:
        i = self.recent_box.current()
        if 0 <= i < len(self.recent):
            self.load(self.recent[i])

    def load(self, path: Path) -> bool:
        try:
            self.result = analyze(read_replay(path))
        except (OSError, ReplayError) as e:
            messagebox.showerror("리플을 읽을 수 없어요", f"{path.name}\n\n{e}")
            return False
        rep = self.result.replay
        self.info.configure(text=f"{short_name(rep.path)}  ·  {rep.map_name}  ·  게임 시간 "
                                 f"{int(rep.seconds // 60):02d}:{int(rep.seconds % 60):02d}")
        self.table.delete(*self.table.get_children())
        for i, (name, team, race, apm, peak, macro, verdict) in enumerate(summary_rows(self.result)):
            self.table.insert("", "end", iid=str(i), tags=(verdict,),
                              values=(name, team, race, apm, f"{peak:,}", f"{macro}번", verdict))
        flagged = [r for r in self.result.players if r.verdict != "정상"]
        if flagged:
            self.table.selection_set(str(self.result.players.index(flagged[0])))
        else:
            self.set_detail("모든 선수가 정상이에요. 사람 손으로 불가능한 입력은 보이지 않아요.")
        return True

    def show_player(self, _event=None) -> None:
        sel = self.table.selection()
        if self.result and sel:
            self.set_detail(player_text(self.result.players[int(sel[0])]))

    def copy(self) -> None:
        if not self.result:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(to_text(self.result))
        self.info.configure(text="결과를 복사했어요. 카톡이나 디스코드에 붙여 넣으면 돼요.")

    def save(self) -> None:
        if not self.result:
            return
        path = filedialog.asksaveasfilename(
            title="텍스트로 저장", defaultextension=".txt",
            initialfile=self.result.replay.path.stem.split(",")[0].strip() + "_체크.txt",
            filetypes=[("텍스트", "*.txt")])
        if path:
            Path(path).write_text(to_text(self.result), encoding="utf-8-sig")
            self.info.configure(text=f"저장했어요: {path}")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    smoke = "--smoke" in argv
    files = [a for a in argv if not a.startswith("--")]
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    app = App(root)
    if files:
        app.load(Path(files[0]))
    if smoke:  # open, render, report and close: used to check a build
        root.update()
        rows = [app.table.item(i, "values") for i in app.table.get_children()]
        print("smoke ok", len(app.recent), rows)
        root.destroy()
        return
    root.mainloop()

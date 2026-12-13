"""Watch the editor's game copy without changing any of its files."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .build import read_json
from .game_files import GAME
from .lab import COPY_STAGE_PREFIX, LAB_MARKER, copy_stage_prefix, skip_copy_entry


DEFAULT_PROFILE = Path(os.environ.get("LOCALAPPDATA", ".")) / "SMB4 Team Mock Neck"


def copied_totals(root, source=False):
    pending = [root]
    size, count = 0, 0
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if source and folder == root and skip_copy_entry(entry.name):
                        continue
                    try:
                        if entry.is_dir():
                            pending.append(entry.path)
                        else:
                            size += entry.stat().st_size
                            count += 1
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            if source:
                raise
    return size, count


def staged_game(lab):
    stages = list(lab.parent.glob(f"{copy_stage_prefix(lab)}*/game"))
    if not stages:
        # Copies started by older editors use an untagged temporary directory.
        stages = [path for path in lab.parent.glob(f"{COPY_STAGE_PREFIX}*/game")
                  if "-" not in path.parent.name.removeprefix(COPY_STAGE_PREFIX)]
    return stages[0] if len(stages) == 1 else None


def read_progress(game, lab, totals):
    marker = lab / LAB_MARKER
    if marker.is_file():
        return "ready", None, totals
    staging = staged_game(lab)
    if staging is None:
        return ("ready" if marker.is_file() else "waiting"), None, totals
    if totals is None:
        totals = copied_totals(game, source=True)
    copied = copied_totals(staging)
    if marker.is_file():
        return "ready", None, totals
    if not staging.is_dir():
        return "waiting", None, totals
    return "copying", copied, totals


class CopyProgressWindow:
    def __init__(self, window, game, lab):
        self.window, self.game, self.lab = window, game, lab
        self.totals = None
        self.executor = ThreadPoolExecutor(max_workers=1)
        window.title("SMB4 test copy progress")
        window.minsize(420, 160)
        window.protocol("WM_DELETE_WINDOW", self.close)
        page = ttk.Frame(window, padding=16)
        page.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Checking the test copy")
        self.detail = tk.StringVar()
        ttk.Label(page, textvariable=self.status).pack(anchor="w")
        self.bar = ttk.Progressbar(page, maximum=100)
        self.bar.pack(fill="x", pady=10)
        ttk.Label(page, textvariable=self.detail, wraplength=430).pack(anchor="w")
        ttk.Button(page, text="Close", command=self.close).pack(anchor="e", pady=(12, 0))
        self.refresh()

    def schedule(self, delay, callback):
        self.timer = self.window.after(delay, callback)

    def refresh(self):
        self.future = self.executor.submit(read_progress, self.game, self.lab, self.totals)
        self.schedule(150, self.update)

    def update(self):
        if not self.future.done():
            self.schedule(150, self.update)
            return
        try:
            state, copied, self.totals = self.future.result()
            self.render(state, copied)
        except OSError as error:
            self.status.set("Could not read copy progress")
            self.detail.set(str(error))
            state = "waiting"
        if state != "ready":
            self.schedule(5000, self.refresh)

    def render(self, state, copied):
        if state == "ready":
            self.bar["value"] = 100
            self.status.set("Test copy ready")
            self.detail.set("Return to Team Mock Neck and click Launch offline.")
        elif state == "waiting":
            self.bar["value"] = 0
            self.status.set("Waiting for the game copy")
            self.detail.set("Start Apply to test copy in the editor. Texture preparation can run before copying starts.")
        else:
            size, files = copied
            total_size, total_files = self.totals
            complete = size >= total_size and files >= total_files
            percent = min(99.9, 100 * size / total_size) if total_size else 0
            self.bar["value"] = 100 if complete else percent
            self.status.set("Applying styles to the copy" if complete else f"Copying game files · {percent:.1f}%")
            self.detail.set(f"{size / 1e9:.2f} GB of {total_size / 1e9:.2f} GB · {files:,} of {total_files:,} files")

    def close(self):
        self.window.after_cancel(self.timer)
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()


def open_stored_copy(window, profile):
    preferences = profile / "editor.json"
    settings = read_json(preferences) if preferences.is_file() else {}
    game = Path(settings.get("game", GAME)).resolve()
    lab = Path(settings.get("lab", profile / "SMB4-Team-Lab")).resolve()
    CopyProgressWindow(window, game, lab)

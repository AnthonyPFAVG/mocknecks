"""Windows editor and installer for Team Mock Neck."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
from uuid import uuid4

from PIL import Image, ImageTk

from .atlas import read_logo
from .build import read_json, sha
from .copy_progress import DEFAULT_PROFILE, open_stored_copy
from .game_files import GAME, atomic_replace
from .identity import CUSTOMIZATION, SAVE_ROOT, inherited_styles, lineage_root, read_teams, save_names, source_teams
from .install import INSTALLED, PENDING, apply_styles, disable
from .launch import start_steam_game
from .proxy import HERE


EXAMPLE = HERE / "styles.example.json"
DEFAULT_COLOR = "#000022"
PLAYABLE_SAVES = "Playable saves"
CUSTOMIZATION_TEAMS = "Customization teams"
ALL_TEAMS = "All team records"


def empty_config():
    return {"styles": {}, "exact": {}, "lineage": {}}


def read_optional(path, default):
    return read_json(path) if path.exists() else default


def write_json(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_replace(path, (json.dumps(values, indent=2) + "\n").encode("utf-8"))


class TeamEditor:
    def __init__(self, window, profile, save_root=SAVE_ROOT):
        self.window = window
        self.profile = profile
        self.save_root = save_root
        self.config = profile / "styles.json"
        self.preferences = profile / "editor.json"
        self.settings = read_optional(self.config, empty_config())
        self.prefs = read_optional(self.preferences, {})
        self.teams = []
        self.team_rows = {}
        self.save_names = {}
        self.save_choices = {}
        self.parents = {}
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.progress = SimpleQueue()
        self.work = None
        self.starting = False
        self.logo = None
        self.art = None
        self.preview_image = None
        self.game = tk.StringVar(value=self.prefs.get("game", str(GAME)))
        self.old_lab = Path(self.prefs.get("lab", profile / "SMB4-Team-Lab"))
        self.search = tk.StringVar()
        self.save_view = tk.StringVar(value=PLAYABLE_SAVES)
        self.scope = tk.StringVar(value="exact")
        self.color = tk.StringVar(value=DEFAULT_COLOR)
        self.heading = tk.StringVar(value="Select a saved team")
        self.logo_label = tk.StringVar(value="No PNG selected")
        self.status = tk.StringVar(value="Loading saved teams")
        self.install_status = tk.StringVar()
        self.scope_note = tk.StringVar()

        window.title("SMB4 Team Mock Neck")
        window.geometry("940x600")
        window.minsize(810, 550)
        window.protocol("WM_DELETE_WINDOW", self.close)
        page = ttk.Frame(window, padding=16)
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        self.path_row(page, 0, "SMB4 installation", self.game, self.browse_game)
        ttk.Label(page, textvariable=self.install_status).grid(row=1, column=0, sticky="w", pady=(4, 0))

        body = ttk.Frame(page)
        body.grid(row=2, column=0, sticky="nsew", pady=12)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2, minsize=300)
        body.rowconfigure(0, weight=1)
        directory = ttk.Frame(body)
        directory.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        directory.columnconfigure(0, weight=1)
        directory.rowconfigure(2, weight=1)
        saves = ttk.Frame(directory)
        saves.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(saves, text="Show").pack(side="left")
        self.save_picker = ttk.Combobox(saves, textvariable=self.save_view, state="readonly", height=14)
        self.save_picker.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.save_picker.bind("<<ComboboxSelected>>", lambda _: self.fill())
        search = ttk.Frame(directory)
        search.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(search, text="Find team or save").pack(side="left")
        ttk.Entry(search, textvariable=self.search).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(search, text="Refresh", command=self.reload).pack(side="left")
        table = ttk.Frame(directory)
        table.grid(row=2, column=0, sticky="nsew")
        self.table = ttk.Treeview(table, columns=("save", "mode", "style"), selectmode="extended")
        for col, name, width in (("#0", "Team", 124), ("save", "Save or league", 134),
                                 ("mode", "Game mode", 134), ("style", "Assignment", 92)):
            self.table.heading(col, text=name, anchor="w")
            self.table.column(col, width=width, minwidth=75)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self.select())

        editor = ttk.LabelFrame(body, text="Collar style", padding=14)
        editor.grid(row=0, column=1, sticky="nsew")
        ttk.Label(editor, textvariable=self.heading, wraplength=280).pack(anchor="w")
        scopes = ttk.Frame(editor)
        scopes.pack(fill="x", pady=(9, 2))
        for title, scope in (("This copy", "exact"), ("Linked copies", "lineage")):
            ttk.Radiobutton(scopes, text=title, value=scope, variable=self.scope,
                            command=self.select).pack(side="left", padx=(0, 12))
        ttk.Label(editor, textvariable=self.scope_note, wraplength=280).pack(anchor="w", pady=(0, 7))
        colors = ttk.Frame(editor)
        colors.pack(fill="x")
        ttk.Label(colors, text="Color").pack(side="left")
        ttk.Entry(colors, textvariable=self.color, width=10).pack(side="left", padx=8)
        ttk.Button(colors, text="Choose color…", command=self.choose_color).pack(side="left")
        self.preview = tk.Canvas(editor, height=96, highlightthickness=1, highlightbackground="#a0a0a0")
        self.preview.pack(fill="x", pady=10)
        self.preview.bind("<Configure>", lambda _: self.draw_preview())
        artwork = ttk.Frame(editor)
        artwork.pack(fill="x")
        ttk.Button(artwork, text="Choose PNG…", command=self.choose_logo).pack(side="left")
        ttk.Button(artwork, text="Clear PNG", command=lambda: self.show_logo(None)).pack(side="left", padx=6)
        ttk.Label(editor, textvariable=self.logo_label, wraplength=275).pack(anchor="w", pady=(4, 10))
        actions = ttk.Frame(editor)
        actions.pack(fill="x")
        self.save_button = ttk.Button(actions, text="Save style", command=self.save_style)
        self.remove_button = ttk.Button(actions, text="Remove assignment", command=self.remove_style)
        self.save_button.pack(side="left")
        self.remove_button.pack(side="left", padx=6)

        footer = ttk.Frame(page)
        footer.grid(row=3, column=0, sticky="ew")
        if EXAMPLE.exists():
            self.example_button = ttk.Button(footer, text="Load example", command=self.load_example)
            self.example_button.pack(side="left")
        else:
            self.example_button = None
        self.launch_button = ttk.Button(footer, text="Launch offline", command=self.launch)
        self.apply_button = ttk.Button(footer, text="Apply styles", command=self.apply)
        self.disable_button = ttk.Button(footer, text="Disable", command=self.disable)
        self.launch_button.pack(side="right")
        self.apply_button.pack(side="right", padx=8)
        self.disable_button.pack(side="right")
        ttk.Label(page, textvariable=self.status, wraplength=800).grid(row=4, column=0, sticky="w", pady=(9, 0))
        self.search.trace_add("write", lambda *_: self.fill())
        self.color.trace_add("write", lambda *_: self.draw_preview())
        self.game.trace_add("write", lambda *_: self.buttons())
        self.reload()

    def path_row(self, parent, row, label, variable, command):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, sticky="ew", pady=3)
        ttk.Label(frame, text=label, width=20).pack(side="left")
        ttk.Entry(frame, textvariable=variable).pack(side="left", fill="x", expand=True)
        ttk.Button(frame, text="Browse…", command=command).pack(side="left", padx=(8, 0))

    def browse_game(self):
        directory = filedialog.askdirectory(parent=self.window, title="Select the SMB4 installation")
        if directory:
            self.game.set(directory)

    def reload(self):
        try:
            self.teams = read_teams(self.save_root)
            self.parents = source_teams(self.teams)
            self.save_names = save_names(self.teams)
            self.save_choices = {f"{self.save_names[team.save]} · {team.mode_label}": team.save
                                 for team in self.teams if team.playable}
            choices = (PLAYABLE_SAVES, *sorted(self.save_choices, key=str.casefold), CUSTOMIZATION_TEAMS, ALL_TEAMS)
            self.save_picker.configure(values=choices)
            view = self.save_view.get()
            if view not in choices or (view == PLAYABLE_SAVES and not self.save_choices):
                self.save_view.set(PLAYABLE_SAVES if self.save_choices else CUSTOMIZATION_TEAMS)
            self.fill()
            count = len(self.save_choices)
            self.status.set(f"{count} playable {'save' if count == 1 else 'saves'} found. Close SMB4 before applying styles."
                            if count else "No playable saves found. You can still style customization teams.")
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def fill(self):
        selected = set(self.table.selection())
        self.table.delete(*self.table.get_children())
        self.team_rows = {}
        lineage = inherited_styles(self.teams, self.settings["lineage"])
        query = self.search.get().casefold().split()
        view = self.save_view.get()
        save = self.save_choices.get(view)
        for team in self.teams:
            if view == PLAYABLE_SAVES and not team.playable:
                continue
            if view == CUSTOMIZATION_TEAMS and team.mode != CUSTOMIZATION:
                continue
            if save is not None and team.save != save:
                continue
            name = self.save_names[team.save]
            summary = f"{team.name} {name} {team.mode_label} {team.guid}".casefold()
            if not all(term in summary for term in query):
                continue
            assigned = ("This copy" if team.guid in self.settings["exact"]
                        else "Linked copies" if team.guid in lineage or team.source in lineage else "")
            key = f"{team.save}|{team.guid}"
            self.team_rows[key] = team
            self.table.insert("", "end", iid=key, text=team.name, values=(name, team.mode_label, assigned))
        self.table.selection_set([key for key in selected if key in self.team_rows])
        self.select()

    def selection(self):
        return [self.team_rows[key] for key in self.table.selection() if key in self.team_rows]

    def targets(self):
        selected = self.selection()
        if self.scope.get() == "lineage":
            return {lineage_root(team, self.parents) for team in selected}
        return {team.guid for team in selected}

    def select(self):
        selected = self.selection()
        text = "Select a saved team"
        if len(selected) == 1:
            team = selected[0]
            text = f"{team.name} · {self.save_names[team.save]} · {team.mode_label}"
        elif selected:
            text = f"{len(selected)} selected team entries"
        self.heading.set(text)
        targets = self.targets()
        suffix = f" · {next(iter(targets))[-8:]}" if len(targets) == 1 else ""
        scope = self.scope.get()
        self.scope_note.set(("Apply to the linked team family" if scope == "lineage" else
                             "Apply to the selected team GUID") + suffix if selected else "")
        settings = self.settings[scope]
        names = {settings.get(guid) for guid in targets}
        name = next(iter(names)) if len(names) == 1 else None
        if name is None and scope == "exact" and len(selected) == 1:
            inherited = inherited_styles(self.teams, self.settings["lineage"])
            name = inherited.get(selected[0].guid) or inherited.get(selected[0].source)
        values = self.settings["styles"].get(name, {})
        self.color.set(values.get("color", DEFAULT_COLOR))
        logo = values.get("logo")
        self.show_logo(self.config.parent / logo if logo else None)
        self.buttons()

    def buttons(self):
        busy = self.work is not None
        game = Path(self.game.get().strip())
        installed, pending = (game / INSTALLED).is_file(), (game / PENDING).is_dir()
        self.install_status.set("Style update interrupted" if pending else
                                "Team Mock Neck installed" if installed else "Team Mock Neck disabled")
        targets = self.targets()
        self.save_button.configure(state="normal" if targets and not busy else "disabled")
        self.remove_button.configure(
            state="normal" if targets.intersection(self.settings[self.scope.get()]) and not busy else "disabled")
        self.launch_button.configure(
            state="normal" if installed and not (pending or busy or self.starting)
            else "disabled")
        self.apply_button.configure(state="disabled" if busy or self.starting else "normal")
        self.disable_button.configure(state="normal" if (installed or pending) and not (busy or self.starting)
                                      else "disabled")
        if self.example_button is not None:
            self.example_button.configure(state="normal" if not self.settings["styles"] and not busy else "disabled")

    def choose_color(self):
        value = self.color.get()
        _, color = colorchooser.askcolor(
            color=value if re.fullmatch(r"#[0-9A-Fa-f]{6}", value) else DEFAULT_COLOR, parent=self.window)
        if color:
            self.color.set(color.upper())

    def choose_logo(self):
        selected = filedialog.askopenfilename(parent=self.window, title="Choose collar artwork",
                                               filetypes=[("PNG images", "*.png")])
        if selected:
            self.show_logo(Path(selected))

    def show_logo(self, logo):
        try:
            self.art = read_logo(logo) if logo else None
            self.logo = logo
            self.logo_label.set(logo.name if logo else "No PNG selected")
        except (OSError, ValueError) as error:
            self.art = None
            self.logo = None
            self.logo_label.set(f"PNG could not be read · {error}")
        self.draw_preview()

    def draw_preview(self):
        color = self.color.get()
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            return
        width, height = self.preview.winfo_width(), self.preview.winfo_height()
        image = Image.new("RGBA", (max(1, width), max(1, height)), color)
        if self.art and image.width > 1 and image.height > 1:
            small = self.art.copy()
            small.thumbnail((80, 72), Image.Resampling.LANCZOS)
            image.alpha_composite(small, ((image.width - small.width) // 2, (image.height - small.height) // 2))
        self.preview_image = ImageTk.PhotoImage(image, master=self.window)
        self.preview.delete("preview")
        self.preview.create_image(0, 0, anchor="nw", image=self.preview_image, tags="preview")

    def save_style(self):
        color = self.color.get().strip().upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", color):
            self.status.set("Enter a six-digit color such as #000022")
            return
        try:
            settings = deepcopy(self.settings)
            # Keep an independent copy so an imported PNG can be moved or replaced.
            logo = None
            if self.logo:
                data = self.logo.read_bytes()
                logo = Path("logos") / f"{sha(data)[:16]}-{self.logo.name}"
                (self.profile / logo.parent).mkdir(parents=True, exist_ok=True)
                atomic_replace(self.profile / logo, data)
            key = uuid4().hex
            settings["styles"][key] = {"color": color, "logo": logo.as_posix() if logo else None}
            for target in self.targets():
                settings[self.scope.get()][target] = key
            self.store_styles(settings)
        except OSError as error:
            self.status.set(str(error))

    def remove_style(self):
        settings = deepcopy(self.settings)
        for guid in self.targets():
            settings[self.scope.get()].pop(guid, None)
        try:
            self.store_styles(settings)
        except OSError as error:
            self.status.set(str(error))

    def store_styles(self, settings):
        used = set(settings["exact"].values()) | set(settings["lineage"].values())
        settings["styles"] = {key: settings["styles"][key] for key in sorted(used)}
        write_json(self.config, settings)
        self.settings = settings
        self.fill()
        self.status.set("Styles saved. Click Apply styles to install them.")

    def load_example(self):
        try:
            settings = read_json(EXAMPLE)
            for style in settings["styles"].values():
                if style.get("logo"):
                    style["logo"] = str((EXAMPLE.parent / style["logo"]).resolve())
            write_json(self.config, settings)
            self.settings = settings
            self.fill()
            self.status.set("Watchmen and Sirloins example loaded. Click Apply styles to install it.")
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def game_path(self):
        source = self.game.get().strip()
        if not source:
            raise ValueError("Choose the SMB4 Steam installation.")
        game = Path(source).resolve()
        if not (game / "supermegabaseball.exe").is_file():
            raise ValueError("Choose the folder that contains supermegabaseball.exe.")
        return game

    def apply(self):
        try:
            game = self.game_path()
            write_json(self.preferences, {**self.prefs, "game": str(game)})
            if not self.config.exists():
                write_json(self.config, self.settings)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.run("Preparing team styles", apply_styles, game, self.save_root, self.config,
                 self.profile, self.old_lab, self.progress.put)

    def disable(self):
        try:
            game = self.game_path()
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.run("Restoring the previous game files", disable, game)

    def run(self, status, action, *args):
        self.status.set(status)
        self.work = self.executor.submit(action, *args)
        self.buttons()
        self.window.after(100, self.poll)

    def poll(self):
        try:
            while True:
                self.status.set(self.progress.get_nowait())
        except Empty:
            pass
        if not self.work.done():
            self.window.after(100, self.poll)
            return
        try:
            self.status.set(self.work.result())
        except PermissionError:
            self.status.set("Windows denied access to the game folder. Reopen the editor as administrator and retry.")
        except (OSError, ValueError, KeyError) as error:
            self.status.set(str(error))
        finally:
            self.work = None
            self.buttons()

    def launch(self):
        try:
            launch = start_steam_game(self.game_path())
            self.starting = True
            self.buttons()
            self.status.set("Starting SMB4 through Steam")
            self.window.after(1000, lambda: self.check_launch(launch))
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def check_launch(self, launch):
        messages = {
            "ready": "Team Mock Neck is running. Open Player Editor → Body.",
            "redirected": "Steam opened a different SMB4 folder. Select that installation in the editor.",
            "unconfirmed": "SMB4 started. Team Mock Neck startup is unconfirmed. Check the mod log.",
            "exited": "SMB4 did not start. Check Steam Offline Mode and the mod log.",
        }
        try:
            state = launch.status()
            if state == "starting":
                self.window.after(1000, lambda: self.check_launch(launch))
                return
            self.status.set(messages[state])
        except OSError as error:
            self.status.set(str(error))
        self.starting = False
        self.buttons()

    def close(self):
        if self.work:
            self.window.bell()
            return
        self.executor.shutdown(wait=False)
        self.window.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--saves", type=Path, default=SAVE_ROOT)
    parser.add_argument("--copy-progress", action="store_true")
    args = parser.parse_args()
    window = tk.Tk()
    try:
        if args.copy_progress:
            open_stored_copy(window, args.profile)
        else:
            TeamEditor(window, args.profile, args.saves)
    except (OSError, ValueError) as error:
        messagebox.showerror("Team Mock Neck", str(error), parent=window)
        window.destroy()
        return
    window.mainloop()


if __name__ == "__main__":
    main()

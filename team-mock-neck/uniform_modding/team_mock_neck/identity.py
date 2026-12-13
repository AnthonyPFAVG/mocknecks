"""Read team identities from SMB4 saves and resolve collar style inheritance."""

from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
from uuid import UUID
import zlib


SAVE_ROOT = Path(os.environ.get("LOCALAPPDATA", ".")) / "Metalhead/Super Mega Baseball 4"
CUSTOMIZATION = "Customization"


@dataclass(frozen=True)
class Team:
    guid: str
    source: str | None
    name: str
    league: str
    save: str
    mode: str = CUSTOMIZATION
    registered: bool | None = None
    completed: bool = False

    @property
    def playable(self):
        return self.mode != CUSTOMIZATION and self.registered is not False

    @property
    def mode_label(self):
        label = self.mode
        if self.completed:
            label += " (complete)"
        if self.registered is False:
            label += " (unregistered)"
        return label


def guid_text(value):
    guid = UUID(value).hex
    if int(guid, 16) == 0:
        raise ValueError("a team GUID cannot be zero")
    return guid


@contextmanager
def open_save(path):
    try:
        raw = path.read_bytes()
        if not raw.startswith(b"SQLite format 3\0"):
            raw = zlib.decompress(raw)
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(raw)
            db.execute("PRAGMA query_only = ON")
            tables = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
            yield db, tables
    except (OSError, sqlite3.Error, ValueError, zlib.error) as error:
        raise ValueError(f"{path.name}: {error}") from error


def league_mode(db, tables, league_id):
    if "t_franchise" in tables:
        franchise = db.execute("SELECT 1 FROM t_franchise WHERE leagueGUID = ?", (league_id,)).fetchone()
        if franchise is not None:
            return "Franchise", False
    if "t_seasons" in tables:
        seasons = db.execute("SELECT elimination, completionDate FROM t_seasons").fetchall()
        if seasons:
            modes = {"Elimination" if elimination else "Season" for elimination, _ in seasons}
            return " / ".join(sorted(modes)), all(date is not None for _, date in seasons)
    return CUSTOMIZATION, False


def team_rows(db, league, save, mode=CUSTOMIZATION, registered=None, completed=False):
    for guid, source, name in db.execute("SELECT GUID, originalGUID, teamName FROM t_teams WHERE isHistorical = 0"):
        if len(guid) != 16 or not any(guid) or (source is not None and len(source) != 16):
            raise ValueError("invalid team identity")
        yield Team(guid.hex(), source.hex() if source and any(source) else None,
                   name, league, save, mode, registered, completed)


def read_teams(root):
    """Read canonical saves and classify the league instances from their populated mode tables."""
    teams = []
    for folder in (root, *(path for path in root.glob("*") if path.is_dir() and path.name.isdecimal())):
        registrations = None
        master = folder / "master.sav"
        if master.is_file():
            with open_save(master) as (db, tables):
                if "t_league_savedatas" in tables:
                    registrations = {guid for guid, in db.execute("SELECT GUID FROM t_league_savedatas WHERE isMissing = 0")}
                teams.extend(team_rows(db, "Master", str(master.relative_to(root))))
        for path in sorted(folder.glob("league-*.sav")):
            with open_save(path) as (db, tables):
                league_id = UUID(path.stem.removeprefix("league-")).bytes
                league = db.execute("SELECT name FROM t_leagues WHERE GUID = ?", (league_id,)).fetchone()
                if league is None:
                    raise ValueError("league GUID differs from the filename")
                mode, completed = league_mode(db, tables, league_id)
                registered = league_id in registrations if registrations is not None else None
                teams.extend(team_rows(db, league[0], str(path.relative_to(root)), mode, registered, completed))
    return sorted(teams, key=lambda team: (team.name.casefold(), team.league.casefold(), team.guid))


def save_names(teams):
    """Add a short save identifier when the league name and game mode would repeat."""
    saves = {team.save: (team.league, team.mode_label) for team in teams}
    counts = Counter(saves.values())
    display = {}
    for save, (name, mode) in sorted(saves.items()):
        if counts[name, mode] > 1:
            name = f"{name} [{Path(save).stem[-8:]}]"
        display[save] = (name, mode)
    counts = Counter(display.values())
    copies = Counter()
    names = {}
    for save, (name, mode) in display.items():
        if counts[name, mode] > 1:
            copies[name, mode] += 1
            name = f"{name} ({copies[name, mode]})"
        names[save] = name
    return names


def source_teams(teams):
    parents = {}
    for team in teams:
        if team.source and team.source != team.guid:
            parents.setdefault(team.guid, set()).add(team.source)
    return parents


def lineage_root(team, parents):
    current = team.guid
    visited = {current}
    while len(sources := parents.get(current, ())) == 1:
        source, = sources
        if source in visited:
            return team.guid
        visited.add(source)
        current = source
    return current


def inherited_styles(teams, rules):
    """Expand known lineages so the runtime can match active and source GUIDs."""
    parents = source_teams(teams)
    inherited = dict(rules)
    for guid in parents:
        if guid in inherited:
            continue
        previous = {guid}
        current = guid
        while sources := parents.get(current):
            # Conflicting source records have no unambiguous inherited style.
            if len(sources) != 1:
                break
            source, = sources
            if source in previous:
                break
            if source in rules:
                inherited[guid] = rules[source]
                break
            previous.add(source)
            current = source
    return inherited

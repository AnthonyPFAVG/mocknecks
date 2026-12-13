"""Discover saved teams, build team styles, and install them into a separate SMB4 copy."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from .build import prepare
from .game_files import GAME
from .identity import SAVE_ROOT, read_teams, save_names
from .lab import install_or_update


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=GAME,
                        help="working SMB4 installation used as a read-only source")
    parser.add_argument("--saves", type=Path, default=SAVE_ROOT, help="SMB4 save directory used for team lookup")
    commands = parser.add_subparsers(dest="command", required=True)
    teams = commands.add_parser("teams", help="find a team's GUIDs and source GUIDs in saves")
    teams.add_argument("--name", default="", help="filter by any part of the team name")
    teams.add_argument("--json", action="store_true")
    build = commands.add_parser("build", help="stage a package into a new directory")
    build.add_argument("config", type=Path)
    build.add_argument("output", type=Path)
    lab = commands.add_parser("lab", help="create a separate game copy or update an existing team lab")
    lab.add_argument("bundle", type=Path)
    lab.add_argument("directory", type=Path)
    lab.add_argument("--copy-player-choices", action="store_true",
                     help="seed the lab toggle settings from the working Mock Neck")
    args = parser.parse_args()

    try:
        if args.command == "teams":
            display_teams(args.saves.resolve(), args.name, args.json)
        elif args.command == "build":
            game, output = args.game.resolve(), args.output.resolve()
            if output.exists() or output.is_relative_to(game):
                raise ValueError("choose a new output directory outside the working game installation")
            with TemporaryDirectory(dir=output.parent, prefix=".team-mock-neck-") as directory:
                stage = Path(directory) / "bundle"
                stage.mkdir()
                manifest = prepare(game, args.saves.resolve(), args.config.resolve(), stage)
                stage.rename(output)
            print(f"Built {len(manifest['exports'])} fitted team albedos in {output}")
        else:
            choices = args.saves / "smb4-mock-neck-players.ini" if args.copy_player_choices else None
            if choices is not None and not choices.is_file():
                raise ValueError(f"the original player choices file was not found at {choices}")
            install_or_update(args.game.resolve(), args.bundle.resolve(), args.directory.resolve(), choices)
            print(f"Team Mock Neck is staged in {args.directory.resolve()}")
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


def display_teams(root, name, as_json):
    teams = read_teams(root)
    results = [team for team in teams if name.casefold() in team.name.casefold()]
    if as_json:
        print(json.dumps([asdict(team) for team in results], indent=2))
        return
    names = save_names(teams)
    for team in results:
        source = f"  source {team.source}" if team.source else ""
        print(f"{team.guid}  {team.name}  [{names[team.save]} / {team.mode_label}]{source}")
    print(f"{len(results)} saved team entries")


if __name__ == "__main__":
    main()

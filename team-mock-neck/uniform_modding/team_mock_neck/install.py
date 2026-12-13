"""Apply Team Mock Neck directly to the Steam installation with a reversible backup."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .build import ASSETS, DLL, INDEX, OPT_IN, SOURCE_INDEXES, prepare, read_json, sha, source_release
from .game_files import ROOT, atomic_replace, check_build, install_lock, read_optional
from .lab import LAB_MARKER, PLAYER_CHOICES, lab_lock, publish_updates, verified_bundle
from .win_game import require_closed


INSTALLED = Path("smb4-team-mock-neck-installed.json")
BACKUP = Path("smb4-team-mock-neck-install-backup")
PENDING = BACKUP / "pending"
ORIGINALS = (INDEX, DLL)
MANAGED = (DLL, INDEX, OPT_IN, INSTALLED)


def digest(data):
    return None if data is None else sha(data)


def read_files(game, paths):
    return {path: read_optional(game / path) for path in paths}


def data_hashes(files):
    return [digest(data) for data in files.values()]


def json_bytes(value):
    return (json.dumps(value, indent=2) + "\n").encode("ascii")


def write_snapshot(folder, files, **metadata):
    folder.mkdir()
    for number, data in enumerate(files.values()):
        if data is not None:
            (folder / str(number)).write_bytes(data)
    (folder / "manifest.json").write_bytes(json_bytes({"sha256": data_hashes(files), **metadata}))


def read_snapshot(folder, paths):
    manifest = read_json(folder / "manifest.json")
    files = {path: read_optional(folder / str(number)) for number, path in enumerate(paths)}
    if not isinstance(manifest, dict) or manifest.get("sha256") != data_hashes(files):
        raise ValueError("The Team Mock Neck backup failed verification.")
    return files, manifest


def root_digest(game):
    with (game / ROOT).open("rb") as asset:
        return hashlib.file_digest(asset, "sha256").hexdigest()


def check_folder(game):
    for path in (ASSETS, BACKUP):
        if not (game / path).resolve().is_relative_to(game):
            raise ValueError("Choose an installation with its assets and mod backup inside the game folder.")
    if (game / LAB_MARKER).exists():
        raise ValueError("Choose the regular Steam installation in the SMB4 installation field.")


def read_original(game):
    files, manifest = read_snapshot(game / BACKUP / "original", ORIGINALS)
    if digest(files[INDEX]) not in SOURCE_INDEXES:
        raise ValueError("The backup contains an unsupported character asset index.")
    return files, manifest


def ensure_original(game):
    index = source_release(game)
    original = {INDEX: index, DLL: read_optional(game / DLL)}
    backup = game / BACKUP
    root_sha256 = root_digest(game)
    if backup.exists():
        saved, manifest = read_original(game)
        if saved == original and manifest.get("root_sha256") == root_sha256:
            return original
    with TemporaryDirectory(dir=game, prefix=".team-mock-neck-backup-") as temporary:
        folder = Path(temporary) / "backup"
        folder.mkdir()
        write_snapshot(folder / "original", original, root_sha256=root_sha256)
        if backup.exists():
            backup.rename(game / f"{BACKUP.name}.previous-{uuid4().hex}")
        folder.rename(backup)
    return original


def validate_installed(game):
    manifest = read_json(game / INSTALLED)
    if not isinstance(manifest, dict):
        raise ValueError("The installed Team Mock Neck record is invalid.")
    for path, key in ((DLL, "dll_sha256"), (INDEX, "index_sha256"), (OPT_IN, "styles_sha256")):
        if sha((game / path).read_bytes()) != manifest.get(key):
            raise ValueError("The installed Team Mock Neck files changed outside the editor.")
    return manifest


def retire_pending(game):
    with TemporaryDirectory(dir=game / BACKUP, prefix=".retired-", ignore_cleanup_errors=True) as temporary:
        (game / PENDING).rename(Path(temporary) / "pending")


def recover_pending(game):
    if not (game / PENDING).exists():
        return
    previous, manifest = read_snapshot(game / PENDING, MANAGED)
    after = manifest.get("after")
    if not isinstance(after, list) or len(after) != len(MANAGED):
        raise ValueError("The Team Mock Neck recovery record is incomplete.")
    current = data_hashes(read_files(game, MANAGED))
    if any(value not in (before, target) for value, before, target in zip(current, data_hashes(previous), after)):
        raise ValueError("Game files changed after an interrupted apply. The backup is available in the game folder.")
    publish_updates(game, previous)
    retire_pending(game)


def commit(game, updates):
    previous = read_files(game, MANAGED)
    with TemporaryDirectory(dir=game / BACKUP, prefix=".prepare-") as temporary:
        folder = Path(temporary) / "rollback"
        write_snapshot(folder, previous, after=[digest(updates[path]) for path in MANAGED])
        folder.rename(game / PENDING)
    try:
        publish_updates(game, updates)
    except (OSError, ValueError, KeyboardInterrupt):
        if read_files(game, MANAGED) == previous:
            retire_pending(game)
        raise
    retire_pending(game)


def seed_players(profile, old_lab, original_choices):
    destination = profile / PLAYER_CHOICES
    if destination.exists():
        return
    profile.mkdir(parents=True, exist_ok=True)
    for source in (old_lab / PLAYER_CHOICES, original_choices):
        if source.is_file():
            atomic_replace(destination, source.read_bytes())
            return


def publish_chunks(game, files):
    for path, data in files.items():
        destination = game / path
        current = read_optional(destination)
        if current is not None and current != data:
            raise ValueError(f"Another file occupies team chunk {path.name}.")
    for path, data in files.items():
        destination = game / path
        if not destination.exists():
            atomic_replace(destination, data)


def apply_styles(game, save_root, config, profile, old_lab, progress):
    require_closed()
    check_folder(game)
    with lab_lock(game), install_lock(game):
        recover_pending(game)
        if (game / INSTALLED).is_file():
            current = validate_installed(game)
            original, saved = read_original(game)
            if current.get("base_index_sha256") != sha(original[INDEX]) or saved.get("root_sha256") != root_digest(game):
                raise ValueError("The game assets changed since Team Mock Neck was enabled.")
            check_build(game)
        else:
            if (game / OPT_IN).exists():
                raise ValueError("An existing team styles activation file belongs to another installation.")
            original = ensure_original(game)
        with TemporaryDirectory(dir=profile, prefix=".bundle-") as temporary:
            bundle = Path(temporary)
            prepare(game, save_root, config, bundle, progress, baseline=original[INDEX])
            files, index, dll, styles = verified_bundle(bundle, original[INDEX])
        require_closed()
        seed_players(profile, old_lab, save_root / "smb4-mock-neck-players.ini")
        progress("Applying styles to the Steam installation")
        publish_chunks(game, files)
        record = {"base_index_sha256": sha(original[INDEX]), "index_sha256": sha(index),
                  "dll_sha256": sha(dll), "styles_sha256": sha(styles)}
        commit(game, {DLL: dll, INDEX: index, OPT_IN: styles, INSTALLED: json_bytes(record)})
    return "Styles applied. Put Steam in Offline Mode before launching."


def disable(game):
    require_closed()
    check_folder(game)
    with lab_lock(game), install_lock(game):
        recover_pending(game)
        if not (game / INSTALLED).is_file():
            return "Team Mock Neck is disabled."
        validate_installed(game)
        original, _ = read_original(game)
        commit(game, {OPT_IN: None, INDEX: original[INDEX], DLL: original[DLL], INSTALLED: None})
    return "Team Mock Neck disabled. Restored the previous character index and DLL."

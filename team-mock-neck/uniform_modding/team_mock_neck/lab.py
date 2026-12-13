"""Copy SMB4 to a separate folder and apply team styles only to that copy."""

from contextlib import contextmanager
import hashlib
import json
import msvcrt
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .build import ASSETS, DLL, INDEX, MAX_CHUNK, OPT_IN, SOURCE_INDEXES, read_json, sha, source_release
from .game_files import CHUNK_PATTERN, atomic_replace, content_id, decompress, index_entry, index_paths, read_optional, write
from .win_game import require_closed


LAB_MARKER = Path("smb4-team-mock-neck-lab.json")
PLAYER_CHOICES = Path("smb4-team-mock-neck-players.ini")
COPY_STAGE_PREFIX = ".team-mock-neck-lab-"


def copy_stage_prefix(lab):
    identity = hashlib.sha256(str(lab).casefold().encode("utf-8")).hexdigest()[:8]
    return f"{COPY_STAGE_PREFIX}{identity}-"


def skip_copy_entry(name):
    return (name.endswith((".bak", ".png")) or name == "smb4-mock-neck-player-backup"
            or name.startswith(".smb4-"))


@contextmanager
def lab_lock(game):
    with (game / ".smb4-team-mock-neck.lock").open("a+b") as file:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise ValueError("another team Mock Neck update is in progress") from error
        yield


def verified_bundle(bundle, baseline):
    manifest = read_json(bundle / "manifest.json")
    required = {"base_index_sha256", "index_sha256", "dll_sha256", "styles_sha256", "chunks"}
    if not isinstance(manifest, dict) or not required <= manifest.keys() or not isinstance(manifest["chunks"], dict):
        raise ValueError("the staged team bundle has an invalid manifest")
    index = (bundle / INDEX.name).read_bytes()
    dll = (bundle / DLL).read_bytes()
    styles = (bundle / OPT_IN).read_bytes()
    chunks = manifest["chunks"]
    names = list(index_paths(index))
    old_names = list(index_paths(baseline))
    expected = old_names[:-1] + list(chunks) if chunks else old_names
    if (sha(baseline) not in SOURCE_INDEXES or manifest["base_index_sha256"] != sha(baseline)
            or sha(index) != manifest["index_sha256"] or sha(dll) != manifest["dll_sha256"]
            or sha(styles) != manifest["styles_sha256"] or names != expected
            or index != b"".join(map(index_entry, names))):
        raise ValueError("the staged team bundle does not match its manifest or source index")
    files = {}
    for position, (name, checksum) in enumerate(chunks.items()):
        match = CHUNK_PATTERN.fullmatch(name)
        if not match or name in old_names:
            raise ValueError("unexpected name in the staged team chunks")
        data = (bundle / name).read_bytes()
        decoded = decompress(data, MAX_CHUNK, position == len(chunks) - 1)
        if sha(data) != checksum or content_id(decoded) != match[1]:
            raise ValueError(f"the staged team chunk failed verification: {name}")
        files[ASSETS / name] = data
    return files, index, dll, styles


def publish_updates(game, updates):
    require_closed()
    previous = {relative: read_optional(game / relative) for relative in updates}
    applied = []
    try:
        for relative, data in updates.items():
            destination = game / relative
            if data == previous[relative]:
                continue
            if read_optional(destination) != previous[relative]:
                raise ValueError(f"The game file changed during apply: {relative}")
            write(destination, data)
            applied.append(relative)
    except (OSError, ValueError, KeyboardInterrupt):
        failed = []
        for relative in reversed(applied):
            try:
                write(game / relative, previous[relative])
            except OSError:
                failed.append(relative.name)
        if failed:
            raise OSError(f"Could not roll back these game files: {', '.join(failed)}") from None
        raise


def apply_lab(game, bundle, baseline, initialize=False):
    if not (game / ASSETS).resolve().is_relative_to(game.resolve()):
        raise ValueError("the lab's asset directory must be inside the lab")
    files, index, dll, styles = verified_bundle(bundle, baseline)
    with lab_lock(game):
        marker = read_optional(game / LAB_MARKER)
        if initialize:
            if marker is not None or (game / INDEX).read_bytes() != baseline:
                raise ValueError("the game copy does not have the expected baseline")
        else:
            if marker is None:
                raise ValueError("choose a new directory or an existing Team Mock Neck lab")
            last = json.loads(marker)
            if (sha((game / INDEX).read_bytes()) != last["index_sha256"]
                    or sha((game / DLL).read_bytes()) != last["dll_sha256"]
                    or ("styles_sha256" in last and sha((game / OPT_IN).read_bytes()) != last["styles_sha256"])
                    or last.get("base_index_sha256", sha(baseline)) != sha(baseline)):
                raise ValueError("the lab's baseline or active style files changed outside Team Mock Neck")
        require_closed()
        for relative, data in files.items():
            destination = game / relative
            current = read_optional(destination)
            if current is not None and current != data:
                raise ValueError(f"another file occupies team chunk {relative.name}")
        for relative, data in files.items():
            destination = game / relative
            if not destination.exists():
                atomic_replace(destination, data)
        record = {"base_index_sha256": sha(baseline), "index_sha256": sha(index),
                  "dll_sha256": sha(dll), "styles_sha256": sha(styles)}
        updates = {
            DLL: dll, INDEX: index, OPT_IN: styles,
            LAB_MARKER: (json.dumps(record, indent=2) + "\n").encode("ascii"),
        }
        publish_updates(game, updates)


def install_or_update(game, bundle, lab, player_choices=None, progress=None):
    if lab == game or lab.is_relative_to(game) or game.is_relative_to(lab):
        raise ValueError("the team lab and working SMB4 installation need separate folders")
    baseline = source_release(game)
    if lab.exists():
        if player_choices is not None:
            raise ValueError("player choices can be copied only when creating a team lab")
        if progress:
            progress("Updating the separate game copy")
        apply_lab(lab, bundle, baseline)
        return
    verified_bundle(bundle, baseline)
    require_closed()

    def ignore(folder, entries):
        if Path(folder) != game:
            return ()
        return [name for name in entries if skip_copy_entry(name)]

    with TemporaryDirectory(dir=lab.parent, prefix=copy_stage_prefix(lab)) as directory:
        copy = Path(directory) / "game"
        if progress:
            progress("Copying SMB4 for the first time · about 21 GB")
        shutil.copytree(game, copy, ignore=ignore)
        if progress:
            progress("Applying styles to the separate game copy")
        apply_lab(copy, bundle, baseline, initialize=True)
        if player_choices is not None:
            shutil.copyfile(player_choices, copy / PLAYER_CHOICES)
        copy.rename(lab)

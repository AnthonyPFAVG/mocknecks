"""Start SMB4 and verify that Team Mock Neck loaded into the expected executable."""

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
from tempfile import gettempdir
from time import monotonic

from .build import DLL, INDEX, OPT_IN, read_json, sha
from .game_files import check_build
from .install import PENDING, validate_installed
from .lab import LAB_MARKER
from .win_game import game_process_paths, require_closed


STEAM_APP_ID = b"1487210"
STARTUP_MESSAGE = b"Team Mock Neck: Body-tab toggle and team styles enabled."


def set_test_app_id(lab):
    """Supply the Steamworks App ID for a direct test launch of this copy."""
    app_id = lab / "steam_appid.txt"
    try:
        with app_id.open("xb") as file:
            file.write(STEAM_APP_ID + b"\n")
    except FileExistsError:
        if app_id.is_symlink() or app_id.read_bytes().strip() != STEAM_APP_ID:
            raise ValueError("The test copy has a different Steam App ID file.") from None


@dataclass(frozen=True)
class Launch:
    executable: Path
    log: Path
    log_offset: int
    deadline: float

    def status(self):
        target = self.executable.resolve()
        processes = game_process_paths()
        local = [pid for pid, path in processes.items() if path.resolve() == target]
        if local:
            try:
                with self.log.open("rb") as file:
                    file.seek(0, 2)
                    length = file.tell()
                    start = self.log_offset if self.log_offset <= length else 0
                    file.seek(max(start, length - 65536))
                    output = file.read()
            except FileNotFoundError:
                output = b""
            if any(f"[{pid}] ".encode("ascii") + STARTUP_MESSAGE in output for pid in local):
                return "ready"
        elif processes:
            return "redirected"
        if monotonic() >= self.deadline:
            return "unconfirmed" if local else "exited"
        return "starting"


def watch_launch(executable):
    log = Path(gettempdir()) / "SMB4-Team-Mock-Neck.log"
    try:
        offset = log.stat().st_size
    except FileNotFoundError:
        offset = 0
    return Launch(executable, log, offset, monotonic() + 60)


def start_steam_game(game):
    require_closed()
    if (game / PENDING).exists():
        raise ValueError("Finish the interrupted style update with Apply styles or Disable first.")
    validate_installed(game)
    launch = watch_launch(game / "supermegabaseball.exe")
    os.startfile(f"steam://run/{STEAM_APP_ID.decode('ascii')}")
    return launch


def start_test_copy(source, lab):
    source, lab = source.resolve(), lab.resolve()
    if source == lab or lab.is_relative_to(source) or source.is_relative_to(lab):
        raise ValueError("Select the separate Team Mock Neck test copy.")
    require_closed()
    manifest = read_json(lab / LAB_MARKER)
    for path, name in ((DLL, "dll_sha256"), (INDEX, "index_sha256"), (OPT_IN, "styles_sha256")):
        if sha((lab / path).read_bytes()) != manifest.get(name):
            raise ValueError("The test copy needs an update. Click Apply to test copy.")
    check_build(lab)
    set_test_app_id(lab)
    executable = lab / "supermegabaseball.exe"
    launch = watch_launch(executable)
    subprocess.Popen([str(executable)], cwd=lab)
    return launch

"""Stage a portable Windows download with Python, Tk, and Pillow included."""

import argparse
from importlib import metadata
from pathlib import Path
import shutil
import sys
import sysconfig
from tempfile import TemporaryDirectory

import PIL

from .proxy import HERE, WORKSPACE


APP_FILES = (
    "SMB4 Team Mock Neck.cmd",
    "SMB4 Team Mock Neck Progress.cmd",
    *(f"uniform_modding/team_mock_neck/{name}" for name in (
        "__main__.py", "atlas.py", "build.py", "copy_progress.py", "editor.py", "game_files.py",
        "identity.py", "install.py", "lab.py", "launch.py", "package_windows.py", "phyre.py",
        "proxy.py", "textures.py", "win_game.py", "bake.inc", "material.hpp", "player.inc",
        "proxy.cpp", "runtime.inc", "style.hpp", "head-fits-rounded.json", "team-runtime.dll",
        "QUICK_START.md",
    )),
)


def package(output, *, runtime_dll=None):
    if sysconfig.get_platform() != "win-amd64":
        raise ValueError("build with 64-bit Windows Python 3.11 or newer")
    if output.exists() or output.suffix.lower() != ".zip":
        raise ValueError("choose a new ZIP output path")
    python = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    with TemporaryDirectory(dir=output.parent, prefix=".team-mock-neck-release-") as directory:
        staging = Path(directory)
        app = staging / "SMB4 Team Mock Neck"
        runtime = app / "runtime"
        runtime.mkdir(parents=True)
        for relative in APP_FILES:
            destination = app / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = runtime_dll if runtime_dll is not None and destination.name == "team-runtime.dll" else WORKSPACE / relative
            shutil.copyfile(source, destination)
        shutil.copyfile(HERE / "QUICK_START.md", app / "README.md")
        license_path = HERE / "LICENSE"
        if not license_path.is_file():
            license_path = WORKSPACE / "LICENSE"
        shutil.copyfile(license_path, app / "LICENSE")
        for filename in ("pythonw.exe", f"{version}.dll", "python3.dll",
                         "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
            shutil.copyfile(python / filename, runtime / filename)
        # An isolated runtime uses the bundled modules, even with another Python on PATH.
        (runtime / f"{version}._pth").write_text("Lib\nDLLs\nLib/site-packages\n..\n", encoding="ascii")
        shutil.copytree(python / "Lib", runtime / "Lib",
                        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests",
                                                      "idlelib", "ensurepip"))
        shutil.copytree(python / "DLLs", runtime / "DLLs",
                        ignore=shutil.ignore_patterns("_test*", "_ctypes_test*", "*.ico"))
        for name in ("tcl8.6", "tk8.6"):
            shutil.copytree(python / "tcl" / name, runtime / "tcl" / name)
        packages = runtime / "Lib/site-packages"
        shutil.copytree(Path(PIL.__file__).parent, packages / "PIL", ignore=shutil.ignore_patterns("__pycache__"))
        pillow = metadata.distribution("Pillow")
        for record in pillow.files or ():
            if any(part == ".." for part in record.parts) or not record.parts[0].lower().startswith("pillow"):
                continue
            source = pillow.locate_file(record)
            if source.is_file():
                destination = packages / record
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
        archive = Path(shutil.make_archive(str(staging / "download"), "zip", staging, app.name))
        archive.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        package(args.output.resolve())
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()

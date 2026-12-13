"""Read and replace the local files used by Team Mock Neck."""

import base64
from contextlib import contextmanager
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
from uuid import uuid4
import zlib


GAME = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Super Mega Baseball 4")
EXE_SHA = "d798e5584cc797746ed2657103f0bb8d2e263f7a2fe7fad3923ebe8a48bb6049"
ASSETS = Path("D3D12/assets")
ROOT = ASSETS / "Root.mt"
DLL = Path("dinput8.dll")
GROUP = "StaticAssetsCharacterShared"
INDEX = ASSETS / f"{GROUP}.mt.index"
CHUNK_PATTERN = re.compile(rf"{GROUP}\.([a-z2-7]{{26}})\.mt")
STOCK_INDEX = "eb8a24453f50512ba00859dbdab4eeee0c8525ee624e27c88c5424de9fff34ed"
FITTED_INDEX = "83f443eadff52999379e3238061f0d01aca47d91ef53a71cd0dbd3c51a8ad9dc"
FITTED_PROXY = "7b5e6ac59fb73221f451524853f0f33f07ef62827c82c7229cd0f4f629c6a1ce"
STOCK_ROOTS = {
    "98a9be416d29aea6a56bda1965c0797c3461a9af84c6e155a18a970b6b3fc684",
    "0fe1a8477834a00e00af9c72f3685d3370e6bffb1e915955531676fa8ee0f3fb",
}
STOCK_HEAD_MAPS = {
    "Head_Male_02_ALB.png.mt.stream": "a7889ffdfaf83a05a3647c41092471cb685893142f7a32c2055e766a8439a2e0",
    "Head_Male_02_Multiply_ALB.png.mt.stream": "67ff735cf5c0c37060a1d9e9b7b104345b51a631d4d12f89eebf5526a8401322",
    "Head_Male_02_NRM.png.mt.stream": "c6490cc80deb68355df9f5b9bff7b7ee3074ee96808c7525be132a0b81bb56f3",
    "Head_Male_02_RGH.png.mt.stream": "27e00fa7962b4b46e67b6ae4fc612c4c23e6f1477e5b87ac0240b2ee603b3af5",
    "Head_Male_03_ALB.png.mt.stream": "117b7072e4dbafdb61c288820d7b2875f16da9c5d79885d05790a9ea687e5a49",
    "Head_Male_03_Multiply_ALB.png.mt.stream": "1bfdd4fc09ef4e438d99c12159242127dd7cf0d0f4b8e61e46d7ca292b8f814a",
    "Head_Male_03_NRM.png.mt.stream": "45b020d2063b46fec59bf10f0259f2ee87ae3732c09e90df6397ab2f5b766564",
    "Head_Male_03_RGH.png.mt.stream": "f2a4b0020a0051ea4f5c71c2c1853a04439ded79a631f46f3517e01ca2824da4",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def atomic_replace(destination, data):
    temp = destination.with_name(f".{uuid4().hex}.team-mock-neck.tmp")
    file = temp.open("xb")
    try:
        with file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


def write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
    else:
        atomic_replace(path, data)


def check_build(game):
    if file_hash(game / "supermegabaseball.exe") != EXE_SHA:
        raise ValueError("Team Mock Neck requires SMB4 Steam build 17068112.")


def compatible_fitted_root(game):
    archive = game / "smb4-mock-neck-player-backup"
    try:
        records = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
        root_sha = file_hash(game / ROOT)
        activation = game / "smb4-mock-neck.offline.ini"
        if not activation.is_file():
            return False
        return any(label != "before" and record["sha256"] == FITTED_PROXY
                   and records[ROOT.as_posix()][label]["sha256"] == root_sha
                   for label, record in records[DLL.as_posix()].items())
    except (KeyError, OSError, ValueError):
        return False


def source_index(game):
    check_build(game)
    index = (game / INDEX).read_bytes()
    maps = game / ASSETS / "characters/baseball/Heads/maps"
    if any(file_hash(maps / name) != checksum for name, checksum in STOCK_HEAD_MAPS.items()):
        raise ValueError("Restore the stock head textures before applying Team Mock Neck.")
    version = sha(index)
    if version == FITTED_INDEX and file_hash(game / DLL) == FITTED_PROXY and compatible_fitted_root(game):
        return index
    if (version == STOCK_INDEX and file_hash(game / ROOT) in STOCK_ROOTS
            and not (game / "smb4-mock-neck.offline.ini").exists()):
        return index
    raise ValueError("Choose a supported Steam installation with stock head assets or the original full-head Mock Neck release.")


@contextmanager
def install_lock(game):
    with (game / ".smb4-mock-neck.install.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise ValueError("Another Mock Neck install or restore is in progress.") from error
        yield


def index_paths(data):
    cursor = 0
    while cursor < len(data):
        length = data[cursor]
        end = cursor + 1 + length
        if not length or end > len(data):
            raise ValueError("Invalid character asset index entry.")
        text = data[cursor + 1:end].decode("ascii")
        cursor = end
        yield text.replace("\\", "/").rsplit("/", 1)[-1]


def index_entry(name):
    virtual = f"assets\\{name}".encode("ascii")
    return bytes([len(virtual)]) + virtual


def content_id(data):
    digest = hashlib.md5(data, usedforsecurity=False).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=").lower()


def decompress(raw, limit, final):
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    data = decoder.decompress(raw, limit + 1)
    if (len(data) > limit or decoder.eof != final or decoder.unconsumed_tail or decoder.unused_data
            or (not final and not raw.endswith(b"\x00\x00\xff\xff"))):
        raise ValueError("Unexpected character asset stream compression.")
    return data

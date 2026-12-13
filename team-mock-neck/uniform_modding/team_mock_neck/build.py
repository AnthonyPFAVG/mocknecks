"""Build a separate team-customizable Mock Neck package for offline SMB4."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import zlib

from .atlas import cluster_for, project_logo, read_logo, stock_fit_clusters, stock_weave
from .game_files import (
    ASSETS, CHUNK_PATTERN, DLL, FITTED_INDEX, GROUP, INDEX, STOCK_INDEX, content_id, decompress,
    index_entry, index_paths, sha, source_index as source_release,
)
from .identity import guid_text, inherited_styles, read_teams
from .textures import PLAYER_HEADS, coverage, head_mesh
from .proxy import HERE


OPT_IN = Path("smb4-team-mock-neck.offline.bin")
SOURCE_INDEXES = {FITTED_INDEX, STOCK_INDEX}
FITS = HERE / "head-fits-rounded.json"
RUNTIME = HERE / "team-runtime.dll"
MAX_CHUNK = 8_000_000
STOCK_TAIL_CLUSTER = 0x78A0A9


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate key in {path.name}: {key}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def load_rules(config):
    settings = read_json(config)
    if (not isinstance(settings, dict) or set(settings) - {"styles", "exact", "lineage"}
            or not isinstance(settings.get("styles"), dict)):
        raise ValueError("define a styles object and assign its styles in exact or lineage")

    def read_map(key):
        mapping = settings.get(key, {})
        if not isinstance(mapping, dict):
            raise ValueError(f"{key} must map team GUIDs to style names")
        result = {}
        for team, style in mapping.items():
            guid = guid_text(team)
            if guid in result or not isinstance(style, str) or style not in settings["styles"]:
                raise ValueError(f"invalid or duplicate {key} assignment for {team}")
            result[guid] = style
        return result

    exact, lineage = read_map("exact"), read_map("lineage")
    names = set(exact.values()) | set(lineage.values())
    styles, identifiers, names_by_digest = [], {}, {}
    salt_in_use = {0, 0xFFFFFFFF, 0x22684EA1}
    fits = FITS.read_bytes()
    for name, values in sorted(settings["styles"].items()):
        if not isinstance(values, dict) or set(values) - {"color", "logo"}:
            raise ValueError(f"style {name!r} must have color and an optional logo")
        color, logo_file = values.get("color"), values.get("logo")
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise ValueError(f"style {name!r} needs an sRGB #RRGGBB color")
        if logo_file is not None and (not isinstance(logo_file, str) or not logo_file):
            raise ValueError(f"style {name!r} needs a PNG path or null for its logo")
        if name not in names:
            continue
        rgb = bytes.fromhex(color[1:])
        logo = read_logo(config.parent / logo_file) if logo_file else None
        identity = hashlib.sha256(b"SMB4 Team Mock Neck 1\0" + fits + rgb)
        if logo is not None:
            identity.update(f"{logo.width}x{logo.height}\0".encode("ascii") + logo.tobytes())
        key = identity.digest()
        if key not in names_by_digest:
            if len(styles) >= 4096:
                raise ValueError("too many distinct collar styles for the Phyre texture names")
            index = len(styles)
            salt = int.from_bytes(key[:4], "little")
            if salt in salt_in_use:
                raise ValueError(f"appearance hash collision for style {name!r}")
            salt_in_use.add(salt)
            names_by_digest[key] = index
            styles.append((f"T{index:03X}", salt, rgb, logo))
        identifiers[name] = names_by_digest[key]
    return styles, {team: identifiers[name] for team, name in exact.items()}, {
        team: identifiers[name] for team, name in lineage.items()
    }


def color_clusters(game, styles, stock, progress=None):
    fits = read_json(FITS)
    maps = game / ASSETS / "characters/baseball/Heads/maps"
    weave = stock_weave(game / ASSETS / "characters/baseball/Bodies/maps") if stock else None
    total = len(PLAYER_HEADS) * len(styles)
    for i, head in enumerate(PLAYER_HEADS):
        if progress:
            progress(f"Fitting team collars · head {i + 1} of {len(PLAYER_HEADS)}")
        mesh = head_mesh(game, head)
        fit = fits[head]
        mask = coverage(mesh, fit["neckline"], fit["side_rise"])
        if weave is not None:
            for alias, payload in stock_fit_clusters(maps, head, mask, weave):
                yield False, alias, payload
        projected = {}
        for j, (prefix, _, rgb, logo) in enumerate(styles):
            decal = None
            if logo is not None:
                key = (logo.size, logo.tobytes())
                if key not in projected:
                    projected[key] = project_logo(mesh, mask, logo, fit["logo_center"], fit["logo_width"])
                decal = projected[key]
            alias, payload = cluster_for(maps, head, prefix, rgb, mask, decal)
            yield i * len(styles) + j + 1 == total, alias, payload


def stage_chunks(game, index, output, clusters, stock=False):
    names = list(index_paths(index))
    last = names[-1]
    # Include the old terminal piece before the first new cluster. Its hash changes,
    # and all earlier working character chunks can be reused byte for byte.
    payload = bytearray(decompress((game / ASSETS / last).read_bytes(), MAX_CHUNK, True))
    if content_id(payload) != CHUNK_PATTERN.fullmatch(last)[1]:
        raise ValueError("the installed terminal character piece has an unexpected payload")
    reader = zlib.decompressobj(-zlib.MAX_WBITS)
    prior = (game / ASSETS / names[-2]).read_bytes()
    if reader.decompress(prior) != decompress(prior, MAX_CHUNK, False):
        raise ValueError("could not open the prior character DEFLATE piece")
    chunks, exports = {}, []

    def publish(final):
        writer = zlib.compressobj(6, wbits=-zlib.MAX_WBITS)
        data = writer.compress(payload) + writer.flush(zlib.Z_FINISH if final else zlib.Z_FULL_FLUSH)
        if decompress(data, MAX_CHUNK, final) != payload or reader.decompress(data) != payload or reader.eof != final:
            raise ValueError("the character stream did not round-trip")
        name = f"{GROUP}.{content_id(payload)}.mt"
        if name in names or name in chunks:
            raise ValueError("duplicate piece in the team character index")
        (output / name).write_bytes(data)
        chunks[name] = sha(data)

    if stock:
        boundary = STOCK_TAIL_CLUSTER
        if payload[boundary:boundary + 4] != b"RYHP":
            raise ValueError("could not find the verified stock character cluster boundary")
        tail = bytes(payload[boundary:])
        del payload[boundary:]
        publish(False)
        payload[:] = tail

    for final, alias, data in clusters:
        if len(payload) + len(data) > MAX_CHUNK:
            publish(False)
            payload.clear()
        payload.extend(data)
        exports.append(alias)
        if final:
            publish(True)
    if not reader.eof or not index.endswith(index_entry(last)) or len(exports) != len(set(exports)):
        raise ValueError("the team character index or texture registry names did not validate")
    index = index[:-len(index_entry(last))]
    index += b"".join(map(index_entry, chunks))
    (output / INDEX.name).write_bytes(index)
    return sha(index), chunks, exports


def style_data(styles, exact, lineage):
    raw = bytearray(b"SMB4TMN1" + struct.pack("<III", len(styles), len(exact), len(lineage)))
    for _, salt, _, _ in styles:
        raw.extend(struct.pack("<I", salt))
    for rules in (exact, lineage):
        for guid, index in sorted(rules.items()):
            raw.extend(bytes.fromhex(guid) + struct.pack("<I", index))
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("the team style table is too large")
    return bytes(raw)


def prepare(game, save_root, config, output, progress=None, *, baseline=None):
    index = source_release(game) if baseline is None else baseline
    if sha(index) not in SOURCE_INDEXES:
        raise ValueError("The original character index is unsupported.")
    styles, exact, lineage = load_rules(config)
    if lineage:
        lineage = inherited_styles(read_teams(save_root), lineage)
    stock = sha(index) == STOCK_INDEX
    if styles:
        clusters = color_clusters(game, styles, stock, progress)
        index_hash, chunks, exports = stage_chunks(game, index, output, clusters, stock)
    else:
        (output / INDEX.name).write_bytes(index)
        index_hash, chunks, exports = sha(index), {}, []
    data = style_data(styles, exact, lineage)
    (output / OPT_IN).write_bytes(data)
    shutil.copyfile(RUNTIME, output / DLL)
    manifest = {
        "base_index_sha256": sha(index),
        "index_sha256": index_hash,
        "dll_sha256": sha((output / DLL).read_bytes()),
        "styles_sha256": sha(data),
        "chunks": chunks,
        "exports": exports,
        "exact": exact,
        "lineage": lineage,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest

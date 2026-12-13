"""Read head meshes and build the fitted Phyre texture payloads."""

from io import BytesIO
import struct
import zlib

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .phyre import parse


SIDE = 1024
PLAYER_HEADS = tuple(f'Head_{sex}_{index:02d}' for sex, count in (('Male', 32), ('Female', 12))
                     for index in range(1, count + 1))
WEIGHTS = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)


def read_cluster(path):
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    data = decoder.decompress(path.read_bytes()) + decoder.flush()
    if not decoder.eof or decoder.unused_data:
        raise ValueError(f"{path.name} is not one complete DEFLATE stream")
    metadata = parse(data, path, "raw deflate")
    if metadata["header"]["platform"] != "21XD":
        raise ValueError(f"unexpected platform in {path.name}")
    return data, metadata


def mesh_lod0(path, uv_stream=None):
    return decode_mesh_lod0(*read_cluster(path), path.name, uv_stream)


def decode_mesh_lod0(data, metadata, name, uv_stream):
    rows = {item['class']: item for item in metadata['instances']}
    vertices = rows['CPUDataBlock']
    indices = rows['CPUDataMeshDatablock']
    segments = rows['PMeshSegment']
    if (indices['count'], indices['objects_size'], segments['count'], segments['objects_size']) != (4, 56, 4, 196):
        raise ValueError(f'unexpected LOD layout in {name}')
    start = vertices['arrays_offset']
    streams = []
    # Read only the first LOD's position and requested UV buffers. A few
    # heads have different stream counts between LODs.
    for i in range(1 if uv_stream is None else uv_stream + 1):
        length, _, stride = struct.unpack_from('<IBI', data, vertices['objects_offset'] + 9 * i)
        streams.append((start, length, stride))
        start += length
    start, length, stride = streams[0]
    if stride != 12:
        raise ValueError('unexpected position format')
    points = list(struct.iter_unpack('<3f', data[start:start + length]))
    length, _, stride = struct.unpack_from('<IBI', data, indices['objects_offset'])
    start = indices['arrays_offset']
    triangles = list(struct.iter_unpack('<3H', data[start:start + length]))
    highest_vertex, index_count = struct.unpack_from('<2I', data, segments['objects_offset'] + 26)
    if (stride != 2 or (highest_vertex + 1, index_count) != (len(points), len(triangles) * 3)
            or any(max(face) >= len(points) for face in triangles)):
        raise ValueError('unexpected mesh index format')
    if uv_stream is None:
        return points, triangles, None
    start, length, stride = streams[uv_stream]
    texcoords = list(struct.iter_unpack('<4e', data[start:start + length]))
    if (stride != 8 or len(texcoords) != len(points)
            or any(not (0 <= u <= 1 and 0 <= v <= 1 and w == q == 0) for u, v, w, q in texcoords)):
        raise ValueError('unexpected head UV layout')
    return points, triangles, [(u, v) for u, v, _, _ in texcoords]


def clip_polygon(vertices, level):
    """Clip (u, v, signed neckline height) vertices to the part below level."""
    result = []
    previous = vertices[-1]
    for current in vertices:
        if (current[2] <= level) != (previous[2] <= level):
            t = (level - previous[2]) / (current[2] - previous[2])
            result.append(tuple(a + t * (b - a) for a, b in zip(previous, current)))
        if current[2] <= level:
            result.append(current)
        previous = current
    return result


def collar_top(x, y, neckline, side_rise):
    return neckline + .082 * y + side_rise * min(1, (abs(x) / .06)**2)


def coverage(mesh, neckline=1.597, side_rise=0):
    points, triangles, uv = mesh
    # Tilt the collar up slightly toward the back to stay above the jersey seam.
    samples = [(u, v, z - collar_top(x, y, neckline, side_rise))
               for (u, v), (x, y, z) in zip(uv, points)]
    painted = Image.new('L', (SIDE, SIDE))
    protected = Image.new('L', (SIDE, SIDE))
    draw, protect = ImageDraw.Draw(painted), ImageDraw.Draw(protected)
    for face in triangles:
        vertices = [samples[i] for i in face]
        for target, polygon in (
            (draw, clip_polygon(vertices, 0)),
            (protect, clip_polygon([(u, v, -h) for u, v, h in vertices], -.003)),
        ):
            if len(polygon) >= 3:
                target.polygon([(u * SIDE, v * SIDE) for u, v, _ in polygon], fill=255)
    # Give UV island edges a sampling gutter while protecting the visible skin.
    if ImageChops.multiply(painted, protected).getbbox():
        raise ValueError('neck and head UV coverage overlap')
    return ImageChops.subtract(painted.filter(ImageFilter.MaxFilter(5)), protected)


def decode_texture(payload, side, dxgi_format):
    header = bytearray(148)
    header[:4] = b'DDS '
    header[84:88] = b'DX10'
    for offset, value in ((4, 124), (8, 0x81007), (12, side), (16, side), (20, len(payload)),
                          (28, 1), (76, 32), (80, 4), (108, 4096), (128, dxgi_format), (132, 3), (140, 1)):
        struct.pack_into('<I', header, offset, value)
    with Image.open(BytesIO(header + payload)) as image:
        return image.convert('RGBA')


def bc7_block(pixels):
    # Three-channel dark fabric plus grayscale stock detail fit a single line
    # well within each 4x4 block. Mode 6 uses two RGBA endpoints and 4-bit weights.
    endpoints = [min(pixels, key=sum), max(pixels, key=sum)]
    quantized = []
    for endpoint in endpoints:
        candidates = [tuple(max(0, min(127, round((c - p) / 2))) * 2 + p for c in endpoint) for p in (0, 1)]
        quantized.append(min(candidates, key=lambda q: sum((a - b)**2 for a, b in zip(q, endpoint))))
    ramp = [tuple(((64 - w) * a + w * b + 32) // 64 for a, b in zip(*quantized)) for w in WEIGHTS]
    indices = [min(range(16), key=lambda i: sum((a - b)**2 for a, b in zip(ramp[i], p))) for p in pixels]
    if indices[0] >= 8:
        quantized.reverse()
        indices = [15 - i for i in indices]
    block, shift = 0x40, 7
    for channel in zip(*quantized):
        for value in channel:
            block |= (value >> 1) << shift
            shift += 7
    for endpoint in quantized:
        block |= (endpoint[0] & 1) << shift
        shift += 1
    for i, index in enumerate(indices):
        block |= index << shift
        shift += 3 if i == 0 else 4
    return block.to_bytes(16, 'little')


def patch_blocks(payload, mask, source, pixel, encode, block_size):
    m = mask.load()
    result = bytearray(payload)
    touched = Image.new('L', mask.size)
    mark = ImageDraw.Draw(touched)
    x0, y0, x1, y1 = mask.getbbox()
    for y in range(y0 // 4 * 4, y1, 4):
        for x in range(x0 // 4 * 4, x1, 4):
            coords = [(x + dx, y + dy) for dy in range(4) for dx in range(4)]
            if not any(m[p] for p in coords):
                continue
            block = [pixel(p) if m[p] else source[p] for p in coords]
            offset = (y // 4 * (SIDE // 4) + x // 4) * block_size
            result[offset:offset + block_size] = encode(block)
            mark.rectangle((x, y, x + 3, y + 3), fill=255)
    return bytes(result), touched


def verify_pixels(source, decoded, mask, touched):
    difference = ImageChops.difference(source, decoded)
    changed = Image.new('L', mask.size)
    for channel in difference.split():
        changed = ImageChops.lighter(changed, channel)
    if ImageChops.multiply(changed, ImageChops.invert(touched)).getbbox():
        raise ValueError('texture round-trip changed an untouched block')
    if not ImageChops.multiply(changed, mask).getbbox():
        raise ValueError('texture round-trip did not change the collar')


def resize_texture_header(header, offset, side, size):
    header = bytearray(header)
    struct.pack_into('<I', header, offset + 6, side.bit_length() - 1)
    struct.pack_into('<2I', header, offset + 15, side, side)
    struct.pack_into('<2I', header, 80, size, size)
    return bytes(header)


def texture_data(path, side, block_size, expand_multiplier=False):
    data, metadata = read_cluster(path)
    end = metadata['header']['section_offsets']['declared_end']
    texture, = [row for row in metadata['instances'] if row['class'] == 'PTexture2D']
    offset = texture['objects_offset']
    dimensions = struct.unpack_from('<2I', data, offset + 15)
    header, payload = data[:end], data[end:]
    if struct.unpack_from('<2I', header, 80) != (len(payload), len(payload)):
        raise ValueError(f'texture payload size differs from its cluster header in {path.name}')
    blocks = (side // 4)**2
    if expand_multiplier and dimensions == (8, 8) and len(payload) == 64:
        # Some heads use a plain white multiplier placeholder. Give the collar
        # full UV resolution and preserve that same white in untouched blocks.
        if (struct.unpack_from('<I', data, offset + 6)[0] != 3
                or decode_texture(payload, 8, 99).getextrema() != ((255, 255),) * 4):
            raise ValueError(f'unexpected low-resolution multiplier in {path.name}')
        payload = payload[:16] * blocks
        return resize_texture_header(header, offset, side, len(payload)), payload
    if dimensions != (side, side) or len(payload) != blocks * block_size:
        raise ValueError(f'unexpected texture layout for {path.name}')
    return header, payload


def pack_texture(header, payload):
    if struct.unpack_from('<2I', header, 80) != (len(payload), len(payload)):
        raise ValueError('texture payload size differs from its cluster header')
    compressor = zlib.compressobj(level=9, wbits=-15)
    raw = header + payload
    package = compressor.compress(raw) + compressor.flush()
    if zlib.decompress(package, -15) != raw:
        raise ValueError('Phyre package failed its round-trip')
    return package


def head_mesh(game, head='Head_Male_02'):
    assets = game / 'D3D12/assets'
    path = assets / 'characters/baseball/Heads/export' / f'{head}.DAE.mt.stream'
    if head == 'Head_Male_01' and not path.is_file():
        chunk = assets / 'StaticAssetsCharacterShared.4vgcgitbw67quoqmcgeh2cislm.mt'
        stock = zlib.decompressobj(-zlib.MAX_WBITS).decompress(chunk.read_bytes())
        start = 0x109c9d
        marker = b'Head_Male_01.DAE#Head_Male_01\x00'
        if stock[0x192292:0x192292 + len(marker)] != marker or stock[start:start + 4] != b'RYHP':
            raise ValueError('could not identify the bundled Male Head 01 cluster')
        data = stock[start:]
        return decode_mesh_lod0(data, parse(data, chunk, 'raw deflate'), head, 4)
    return mesh_lod0(path, uv_stream=4)


def bc4_block(values):
    high, low = max(values), min(values)
    if high == low:
        return bytes((high, low)) + bytes(6)
    ramp = [high, low] + [((7 - i) * high + i * low + 3) // 7 for i in range(1, 7)]
    indices = [min(range(8), key=lambda i: abs(ramp[i] - v)) for v in values]
    return bytes((high, low)) + sum(index << (i * 3) for i, index in enumerate(indices)).to_bytes(6, 'little')


def surface_texture(path, mask, pixel, channels):
    block_size = channels * 8
    dxgi_format = {1: 80, 2: 83}[channels]
    header, payload = texture_data(path, SIDE, block_size)
    source = decode_texture(payload, SIDE, dxgi_format)

    def encode(block):
        return b''.join(bc4_block(values) for values in list(zip(*block))[:channels])

    result, touched = patch_blocks(payload, mask, source.load(), pixel, encode, block_size)
    verify_pixels(source, decode_texture(result, SIDE, dxgi_format), mask, touched)
    return pack_texture(header, result)


def mirrored_coordinate(value, size):
    repeat = value % (size * 2)
    return min(repeat, 2 * size - 1 - repeat)

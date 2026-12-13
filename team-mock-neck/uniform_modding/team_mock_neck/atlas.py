"""Project team art into a separate albedo map on each approved collar fit."""

from math import ceil, cos, floor, radians, sin
import struct
import zlib

from PIL import Image, ImageChops, ImageFilter

from .textures import (
    SIDE, bc7_block, decode_texture, mirrored_coordinate, patch_blocks, surface_texture, texture_data,
)


def read_logo(path):
    with Image.open(path, formats=["PNG"]) as original:
        rgba = original.convert("RGBA")
    if not rgba.getchannel("A").getbbox():
        raise ValueError(f"{path} is a fully transparent logo")
    rgba.thumbnail((172, 172), Image.Resampling.LANCZOS)
    if not rgba.getchannel("A").getbbox():
        raise ValueError(f"{path} has no visible pixels at collar size")
    return rgba


def project_logo(mesh, mask, logo, center, max_width):
    # Match the accepted front-left projection and the approved logo's 344:328 box.
    points, faces, uvs = mesh
    width = min(max_width, max_width * (328 / 344) * logo.width / logo.height)
    height = width * logo.height / logo.width
    c, s = cos(radians(38)), sin(radians(38))
    ox, oy, oz = center
    projected = [
        (.5 + (c * (x - ox) + s * (y - oy)) / width, .5 - (z - oz) / height,
         s * (x - ox) - c * (y - oy))
        for x, y, z in points
    ]
    result = Image.new("RGBA", mask.size)
    dest, collar, art = result.load(), mask.load(), logo.load()
    for face in faces:
        samples = list(zip(*(projected[i] for i in face)))
        if any(min(axis) >= 1 or max(axis) <= 0 for axis in samples[:2]) or max(samples[2]) < -.02:
            continue
        (ax, ay), (bx, by), (cx, cy) = [(u * SIDE, v * SIDE) for u, v in (uvs[i] for i in face)]
        area = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(area) < 1e-9:
            continue
        for y in range(max(0, floor(min(ay, by, cy))), min(SIDE, ceil(max(ay, by, cy)))):
            for x in range(max(0, floor(min(ax, bx, cx))), min(SIDE, ceil(max(ax, bx, cx)))):
                if not collar[x, y]:
                    continue
                dx, dy = x + .5 - cx, y + .5 - cy
                a = ((by - cy) * dx + (cx - bx) * dy) / area
                b = ((cy - ay) * dx + (ax - cx) * dy) / area
                weights = (a, b, 1 - a - b)
                if min(weights) < -1e-7:
                    continue
                u, v, depth = (sum(w * t for w, t in zip(weights, axis)) for axis in samples)
                if 0 <= u < 1 and 0 <= v < 1 and depth >= -.02:
                    dest[x, y] = art[int(u * logo.width), int(v * logo.height)]
    return result


def color_payload(rgb, mask, decal=None):
    cloth = (*rgb, 255)
    payload = bc7_block([cloth] * 16) * (SIDE // 4)**2
    background = Image.new("RGBA", (SIDE, SIDE), cloth)
    touched = Image.new("L", mask.size)
    if decal is not None:
        alpha = decal.getchannel("A")
        if not alpha.getbbox():
            raise ValueError("the PNG did not project onto the fitted collar")
        pixels = Image.alpha_composite(background, decal).load()
        payload, touched = patch_blocks(payload, alpha, background.load(),
                                        lambda point: pixels[point], bc7_block, 16)
    decoded = decode_texture(payload, SIDE, 99).convert("RGB")
    unchanged = ImageChops.subtract(mask, touched)
    color_error = ImageChops.difference(decoded, background.convert("RGB"))
    for channel in color_error.split():
        if ImageChops.multiply(channel, unchanged).getextrema()[1] > 1:
            raise ValueError("the decoded fabric color differs from the selected sRGB color")
    return payload


def named_cluster(name, alias, header, payload):
    if len(alias) != len(name) or header.count(name.encode()) != 4:
        raise ValueError(f"unexpected export metadata for {name}")
    if struct.unpack_from("<2I", header, 0x50) != (len(payload), len(payload)):
        raise ValueError(f"incorrect Phyre GPU length for {alias}")
    return alias, header.replace(name.encode(), alias.encode()) + payload


def cluster_for(maps, head, prefix, rgb, mask, decal=None):
    name = f"{head}_ALB.png"
    # The fitted color atlas uses the full-resolution stock albedo header.
    header, _ = texture_data(maps / f"{name}.mt.stream", SIDE, 16)
    _, sex, number = head.split("_")
    alias = f"Head_{prefix}{'FE' if sex == 'Female' else ''}_{number}_ALB.png"
    return named_cluster(name, alias, header, color_payload(rgb, mask, decal))


def stock_weave(maps):
    prefix = "Player_Male_Average_Undershirt_WristCut_"
    patch = (256, 56, 320, 120)
    _, payload = texture_data(maps / (prefix + "MSK.png.mt.stream"), 512, 8)
    if decode_texture(payload, 512, 80).getchannel("R").crop(patch).getextrema()[0] < 250:
        raise ValueError("the weave sample is outside the stock undershirt mask")
    _, payload = texture_data(maps / (prefix + "NRM.png.mt.stream"), 512, 16)
    weave = decode_texture(payload, 512, 83).crop(patch).convert("RGB")
    smooth = weave.filter(ImageFilter.GaussianBlur(3)).load()
    detail = weave.load()

    def normal(point):
        p = tuple(mirrored_coordinate(value, size) for value, size in zip(point, weave.size))
        return tuple(128 + a - b for a, b in zip(detail[p][:2], smooth[p][:2]))

    return normal


def stock_fit_clusters(maps, head, mask, normal):
    """Generate the approved shared fabric mask and surface maps from stock assets."""
    _, sex, number = head.split("_")
    name = f"{head}_Multiply_ALB.png"
    header, _ = texture_data(maps / f"{name}.mt.stream", SIDE, 16, expand_multiplier=True)
    black, white = (0, 0, 0, 255), (255, 255, 255, 255)
    background = Image.new("RGBA", mask.size, black)
    payload, _ = patch_blocks(bc7_block([black] * 16) * (SIDE // 4)**2,
                              mask, background.load(), lambda _: white, bc7_block, 16)
    if ImageChops.difference(decode_texture(payload, SIDE, 99).getchannel("R"), mask).getbbox():
        raise ValueError(f"the decoded collar mask differs from the fit for {head}")
    alias = f"Head_{'Coat' if sex == 'Male' else 'Fabric'}_{number}_Multiply_ALB.png"
    yield named_cluster(name, alias, header, payload)

    for suffix, sample, channels in (("NRM", normal, 2), ("RGH", lambda _: (240,), 1)):
        name = f"{head}_{suffix}.png"
        stock = maps / f"{name}.mt.stream"
        decoded = zlib.decompress(surface_texture(stock, mask, sample, channels), -zlib.MAX_WBITS)
        size = SIDE**2 * channels // 2
        alias = f"Head_{'Mock' if sex == 'Male' else 'Collar'}_{number}_{suffix}.png"
        yield named_cluster(name, alias, decoded[:-size], decoded[-size:])

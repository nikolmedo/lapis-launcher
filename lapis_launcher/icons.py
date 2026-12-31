"""Icons as tuples of strings, '#' = ink. Always SIZE x SIZE once loaded."""

import ctypes as C
import struct
from functools import lru_cache
from math import floor
from pathlib import Path

SIZE = 96
SYSTEM_DIR = Path("/usr/share/lapis-hwserviced/gui/mono/sprites/Icons/16x16")
FALLBACK = "emptyFrame"


def load(name, base=Path(".")):
    """Load a system icon by name, or a .png / .txt file relative to `base`."""
    if name.endswith(".png"):
        rows = _read_png(base / name)
    elif name.endswith(".txt"):
        rows = _read_text((base / name).read_text())
    else:
        if "/" in name:
            raise ValueError(f"icon {name!r} is not a system icon, .png or .txt")
        return _system(name)
    return _fit(rows)


@lru_cache(maxsize=None)
def _system(name):
    return _fit(_read_mono((SYSTEM_DIR / f"{name}.mono").read_bytes()))


def _read_mono(data):
    """Vendor format: magic, width, height, stride, flags, then the ink plane."""
    magic, width, height, stride, _ = struct.unpack_from("<4sHHHH", data)
    if magic != b"MONO":
        raise ValueError("not a MONO file")
    return ["".join("#" if data[12 + y * stride + (x >> 3)] >> (7 - (x & 7)) & 1 else "."
                    for x in range(width)) for y in range(height)]


def _read_text(text):
    lines = text.rstrip().splitlines()
    width = max(map(len, lines), default=0)
    if not width:
        raise ValueError("empty icon")
    return ["".join("#" if c == "#" else "." for c in line.ljust(width)) for line in lines]


def _read_png(path):
    """Dark opaque pixels are ink. An all-light logo falls back to its shape."""
    cairo = C.CDLL("libcairo.so.2")
    for function, result in (("create_from_png", C.c_void_p), ("get_data", C.c_void_p)):
        getattr(cairo, f"cairo_image_surface_{function}").restype = result
    path.stat()  # a clear error when the file is missing
    surface = C.c_void_p(cairo.cairo_image_surface_create_from_png(str(path).encode()))
    try:
        if cairo.cairo_surface_status(surface):
            raise ValueError(f"cannot read {path}")
        kind = cairo.cairo_image_surface_get_format(surface)
        if kind not in (0, 1):  # ARGB32, RGB24
            raise ValueError(f"{path}: save it as an RGB or RGBA PNG")
        width = cairo.cairo_image_surface_get_width(surface)
        height = cairo.cairo_image_surface_get_height(surface)
        stride = cairo.cairo_image_surface_get_stride(surface)
        data = C.string_at(cairo.cairo_image_surface_get_data(surface), stride * height)
    finally:
        cairo.cairo_surface_destroy(surface)
    dark, shape = [], []
    for y in range(height):
        dark_row = shape_row = ""
        for x in range(width):
            blue, green, red, alpha = data[y * stride + x * 4:y * stride + x * 4 + 4]
            opaque = kind == 1 or alpha > 127
            shape_row += "#" if opaque else "."
            dark_row += "#" if opaque and red * 3 + green * 6 + blue < 1280 else "."
        dark.append(dark_row)
        shape.append(shape_row)
    return dark if any("#" in row for row in dark) else shape


def _smooth(rows):
    """Enlarge a square picture to SIZE, turning pixel steps into curves."""
    side = len(rows)
    ink = [[c == "#" for c in row] for row in rows]
    steps = []  # the two source pixels around each target pixel, and the mix
    for n in range(SIZE):
        at = (n + 0.5) * side / SIZE - 0.5
        low = floor(at)
        steps.append((max(0, low), min(side - 1, low + 1), at - low))
    return tuple("".join(
        # Below one half, so that pixels touching by a corner stay joined.
        "#" if (ink[a][c] * (1 - h) + ink[a][d] * h) * (1 - v)
        + (ink[b][c] * (1 - h) + ink[b][d] * h) * v > 0.42 else "."
        for c, d, h in steps) for a, b, v in steps)


def _fit(rows):
    """Center in a square and scale to SIZE, smoothing small pixel art as it grows."""
    width, height = len(rows[0]), len(rows)
    side = max(width, height)
    left, top = (side - width) // 2, (side - height) // 2
    blank = "." * side
    rows = [blank] * top + [("." * left + row).ljust(side, ".") for row in rows] \
        + [blank] * (side - top - height)
    if side < SIZE:
        return _smooth(rows)
    pick = [(2 * n + 1) * side // (2 * SIZE) for n in range(SIZE)]
    return tuple("".join(rows[y][x] for x in pick) for y in pick)

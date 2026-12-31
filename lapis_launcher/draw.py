"""1-bit canvas and FreeType text, through ctypes to avoid dependencies."""

import ctypes as C

WIDTH, HEIGHT = 400, 240
FONT_DIR = "/usr/share/fonts/truetype/liberation/"

_long, _ptr = C.c_long, C.c_void_p


class _Bitmap(C.Structure):
    _fields_ = [("rows", C.c_uint), ("width", C.c_uint), ("pitch", C.c_int),
                ("buffer", _ptr), ("num_grays", C.c_ushort),
                ("pixel_mode", C.c_ubyte), ("palette_mode", C.c_ubyte), ("palette", _ptr)]


class _GlyphSlot(C.Structure):
    _fields_ = [("library", _ptr), ("face", _ptr), ("next", _ptr), ("glyph_index", C.c_uint),
                ("generic", _ptr * 2), ("metrics", _long * 8), ("linear", _long * 2),
                ("advance", _long * 2), ("format", C.c_int), ("bitmap", _Bitmap),
                ("bitmap_left", C.c_int), ("bitmap_top", C.c_int)]


class _Face(C.Structure):
    _fields_ = [("head", _long * 5), ("family", _ptr), ("style", _ptr),
                ("num_fixed_sizes", C.c_int), ("available_sizes", _ptr),
                ("num_charmaps", C.c_int), ("charmaps", _ptr), ("generic", _ptr * 2),
                ("bbox", _long * 4), ("units_per_em", C.c_ushort), ("shorts", C.c_short * 7),
                ("glyph", C.POINTER(_GlyphSlot))]


_FaceP = C.POINTER(_Face)
_ft = C.CDLL("libfreetype.so.6")
_ft.FT_New_Face.argtypes = [_ptr, C.c_char_p, _long, C.POINTER(_FaceP)]
_ft.FT_Set_Pixel_Sizes.argtypes = [_FaceP, C.c_uint, C.c_uint]
_ft.FT_Load_Char.argtypes = [_FaceP, C.c_ulong, C.c_int32]
_ft.FT_Get_Char_Index.argtypes = [_FaceP, C.c_ulong]
_LOAD_RENDER_MONO = 0x4 | (2 << 16)  # FT_LOAD_RENDER | FT_LOAD_TARGET_MONO

_library = _ptr()
if _ft.FT_Init_FreeType(C.byref(_library)):
    raise RuntimeError("could not initialize FreeType")


class Font:
    def __init__(self, name, size):
        self._face = _FaceP()
        if _ft.FT_New_Face(_library, (FONT_DIR + name).encode(), 0, C.byref(self._face)):
            raise RuntimeError(f"could not open font {name}")
        _ft.FT_Set_Pixel_Sizes(self._face, 0, size)
        self._cache = {}

    def glyph(self, char):
        """(advance, left, top, width, [rows as integers])"""
        if char not in self._cache:
            if not _ft.FT_Get_Char_Index(self._face, ord(char)):
                char_code = ord("?")  # emoji and others missing from the font
            else:
                char_code = ord(char)
            if _ft.FT_Load_Char(self._face, char_code, _LOAD_RENDER_MONO):
                return (0, 0, 0, 0, [])
            slot = self._face.contents.glyph.contents
            bmp = slot.bitmap
            data = C.string_at(bmp.buffer, bmp.rows * bmp.pitch) if bmp.rows else b""
            shift = bmp.pitch * 8 - bmp.width
            rows = [int.from_bytes(data[i * bmp.pitch:(i + 1) * bmp.pitch], "big") >> shift
                    for i in range(bmp.rows)]
            self._cache[char] = (slot.advance[0] >> 6, slot.bitmap_left, slot.bitmap_top,
                                 bmp.width, rows)
        return self._cache[char]

    def width(self, text):
        return sum(self.glyph(c)[0] for c in text)

    def fit(self, text, width):
        """Shorten with an ellipsis to fit in `width` pixels."""
        if self.width(text) <= width:
            return text
        while text and self.width(text + "…") > width:
            text = text[:-1]
        return text.rstrip() + "…"


class Canvas:
    """Each row is a WIDTH-bit integer; bit 1 = ink, MSB on the left."""

    def __init__(self):
        self.rows = [0] * HEIGHT

    def _apply(self, y, x, width, bits, ink):
        if not 0 <= y < HEIGHT:
            return
        shift = WIDTH - x - width
        bits = bits << shift if shift >= 0 else bits >> -shift
        bits &= (1 << WIDTH) - 1
        self.rows[y] = self.rows[y] | bits if ink else self.rows[y] & ~bits

    def rect(self, x, y, w, h, ink=True):
        if w > 0:
            for row in range(y, y + h):
                self._apply(row, x, w, (1 << w) - 1, ink)

    def frame(self, x, y, w, h):
        self.rect(x, y, w, 1)
        self.rect(x, y + h - 1, w, 1)
        self.rect(x, y, 1, h)
        self.rect(x + w - 1, y, 1, h)

    def bitmap(self, x, y, rows, ink=True):
        """Draw an icon given as a list of strings ('#' = ink)."""
        for dy, row in enumerate(rows):
            self._apply(y + dy, x, len(row), int(row.replace("#", "1").replace(".", "0"), 2), ink)

    def text(self, x, baseline, text, font, ink=True, right=False):
        """Draw text and return the final x. With right=True, `x` is the right edge."""
        if right:
            x -= font.width(text)
        for char in text:
            advance, left, top, width, rows = font.glyph(char)
            for dy, bits in enumerate(rows):
                self._apply(baseline - top + dy, x + left, width, bits, ink)
            x += advance
        return x

    def to_wire(self, dark=False):
        """MONO_1BPP_MSB_FIRST, where 0 = black and 1 = white."""
        mask = 0 if dark else (1 << WIDTH) - 1
        return b"".join((row ^ mask).to_bytes(WIDTH // 8, "big") for row in self.rows)


def write_png(path, wire, scale=1):
    """Save a display frame as a PNG, for review."""
    import struct
    import zlib

    lines = []
    for y in range(HEIGHT):
        row = wire[y * 50:(y + 1) * 50]
        pixels = b"".join((b"\xff" if row[x >> 3] >> (7 - (x & 7)) & 1 else b"\x00") * scale
                          for x in range(WIDTH))
        lines.append((b"\x00" + pixels) * scale)

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", WIDTH * scale, HEIGHT * scale, 8, 0, 0, 0, 0)
    with open(path, "wb") as out:
        out.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                  + chunk(b"IDAT", zlib.compress(b"".join(lines))) + chunk(b"IEND", b""))

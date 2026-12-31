"""Motion and shading for a 1-bit screen: tweens, dithered shapes, scaled icons."""

from functools import lru_cache
from math import sqrt

from .draw import HEIGHT, WIDTH

_FULL = (1 << WIDTH) - 1
_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


class Tween:
    """A number that eases to its target. Retargeting mid-way starts from where it is."""

    def __init__(self, value=0.0):
        self.jump(value)

    def jump(self, value):
        self._from = self.target = value
        self._start, self._length = 0.0, 0.0

    def to(self, target, now, length):
        self._from, self.target = self.at(now), target
        self._start, self._length = now, length

    def moving(self, now):
        return now < self._start + self._length

    def at(self, now):
        if not self.moving(now):
            return self.target
        left = 1 - max(0.0, now - self._start) / self._length
        return self.target + (self._from - self.target) * left ** 3


@lru_cache(maxsize=None)
def _shade(level):
    """Four screen-wide rows with `level` sixteenths of the pixels lit."""
    return [int("".join("1" if _BAYER[y][x % 4] < level else "0" for x in range(WIDTH)), 2)
            for y in range(4)]


def _span(x, w):
    """Bits of a horizontal run, clipped to the screen."""
    left, right = max(0, x), min(WIDTH, x + w)
    return ((1 << (right - left)) - 1) << (WIDTH - right) if right > left else 0


def _round_rows(x, y, w, h, r):
    r = min(r, w // 2, h // 2)
    for dy in range(h):
        edge = min(dy, h - 1 - dy)
        inset = round(r - sqrt(r * r - (r - edge - 0.5) ** 2)) if edge < r else 0
        if 0 <= y + dy < HEIGHT:
            yield y + dy, _span(x + inset, w - 2 * inset)


def plate(c, x, y, w, h, r, light=1.0):
    """Opaque rounded rectangle, from black (0) through dithered grays to white (1)."""
    shade = _shade(round(light * 16))
    for row, bits in _round_rows(x, y, w, h, r):
        c.rows[row] = c.rows[row] & ~bits | bits & shade[row & 3]


def invert(c, x, y, w, h, r):
    for row, bits in _round_rows(x, y, w, h, r):
        c.rows[row] ^= bits


def dim(c, amount):
    """Darken what is drawn so far; 0 leaves it, 1 turns it off."""
    shade = _shade(round((1 - amount) * 16))
    c.rows = [bits & shade[y & 3] for y, bits in enumerate(c.rows)]


def slide(c, other, amount):
    """Push `c` out to the left while `other` comes in from the right."""
    dx = round(WIDTH * amount)
    c.rows = [(a << dx | b >> (WIDTH - dx)) & _FULL for a, b in zip(c.rows, other.rows)]


@lru_cache(maxsize=400)
def scaled(icon, size):
    """An icon as `size` integers of `size` bits."""
    source = len(icon)
    columns = [(2 * x + 1) * source // (2 * size) for x in range(size)]
    return [int("".join("1" if row[x] == "#" else "0" for x in columns), 2)
            for row in (icon[(2 * y + 1) * source // (2 * size)] for y in range(size))]


def icon(c, cx, cy, picture, size, ink=True):
    x, y = cx - size // 2, cy - size // 2
    shift = WIDTH - x - size
    for dy, bits in enumerate(scaled(picture, size)):
        if 0 <= y + dy < HEIGHT:
            bits = (bits << shift if shift >= 0 else bits >> -shift) & _FULL
            c.rows[y + dy] = c.rows[y + dy] | bits if ink else c.rows[y + dy] & ~bits

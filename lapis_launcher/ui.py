"""Screens and all on-screen text. Drawing only: no system access, no clock.

Positions and amounts arrive as fractions, so every screen can be drawn mid-motion.
"""

from math import floor

from . import fx
from .draw import WIDTH, Canvas, Font

LOOP = 5            # with this many cards the carousel is endless
LIST_ROWS = 7
PHASES = 8          # frames in the looping details

_CARD_Y, _BIG, _SMALL = 97, 132, 84
_LIST_Y, _ROW_H = 30, 23
_FOOT_Y = 196       # the system toolbar starts at 215

_small = Font("LiberationSans-Bold.ttf", 12)
_text = Font("LiberationSans-Regular.ttf", 12)
_name = Font("LiberationSans-Bold.ttf", 20)
_brand = Font("LiberationSans-Bold.ttf", 15)

SERVICES_NAME = "Services"
MESSAGES = {
    "closed": "Closing", "failed": "That failed. See the log", "no_window": "Running, no screen",
    "unreachable": "Press B to reach this app", "protected": "The system needs this service",
}

_FINGERPRINT = """
...#####...
..#.....#..
.#..###..#.
#..#...#..#
#.#..#..#.#
#.#.#.#.#.#
#.#.#.#.#.#
..#.#.#.#..
.#..#.#..#.
...#..#.#..
..#..#..#..""".split()
_LOCK = """
..#####..
.##...##.
.#.....#.
.#.....#.
#########
#########
####.####
####.####
#########
#########""".split()
_BARS = ((4, 9, 6), (7, 12, 4), (10, 8, 3), (12, 5, 6), (9, 3, 10), (6, 5, 12), (3, 8, 9), (3, 11, 6))


def _header(c, title, right):
    c.text(10, 19, title, _brand)
    c.text(390, 18, right, _small, right=True)


def _chips(c, x, y, hints):
    """Button hints. Returns the final x; `x` None centers them."""
    if x is None:
        x = (WIDTH - sum(22 + _small.width(label) + 16 for _, label in hints) + 16) // 2
    for button, label in hints:
        fx.plate(c, x, y, 17, 17, 8)
        if button == "print":
            c.bitmap(x + 3, y + 3, _FINGERPRINT, ink=False)
        else:
            c.text(x + (17 - _small.width(button)) // 2, y + 13, button, _small, ink=False)
        x = c.text(x + 22, y + 13, label, _small) + 16
    return x


def hints_for(item):
    """What the buttons do to a card. None is the services card."""
    if item is None:
        return [("A", "View"), ("B", "Switch")]
    if item.state in ("stopped", "failed"):
        return [("A", "Open"), ("B", "Switch")]
    go = []
    if item.win:
        go = [("A", "Go" if item.app and item.app.raises else "Restart")]
    return go + [("print", "Close"), ("B", "Switch")]


def _badge(c, x, y, state, phase, light):
    """State mark in the top right corner of a card."""
    if state == "running":
        for n, height in enumerate(_BARS[phase]):
            c.rect(x - 13 + n * 5, y + 12 - height, 3, height, not light)
    elif state == "starting":
        for n in range(3):
            c.rect(x - 14 + n * 6, y + 5, 3, 3, (n == phase % 3) != light)
    elif state == "failed":
        fx.plate(c, x - 14, y - 1, 15, 15, 7, 0 if light else 1)
        c.text(x - 8, y + 11, "!", _small, light)


def _pips(c, position, total):
    if total > 16:
        c.text(200 - 12, 18, f"{round(position) % total + 1}/{total}", _small)
        return
    left = 200 - total * 5
    for n in range(total):
        away = abs(n - position % total)
        near = max(0.0, 1 - min(away, total - away))
        width = 3 + round(6 * near)
        fx.plate(c, left + n * 10 + 5 - width // 2, 12, width, 3, 1)


def carousel(items, services_icon, position, selected, phase=0, arrive=1.0, footer=1.0):
    """`position` is the card at the center; `arrive` < 1 spreads the cards out."""
    c = Canvas()
    entries = [*items, None]
    total = len(entries)
    _header(c, "Lapis", f"{sum(i.state == 'running' for i in items)} running")
    _pips(c, position, total)
    around = range(floor(position) - 2, floor(position) + 4)
    # Far cards first, so the one in focus ends on top.
    for n in sorted(around, key=lambda n: -abs(n - position)):
        if total < LOOP and not 0 <= n < total:
            continue
        _card(c, entries[n % total], services_icon, n - position, phase, arrive)
    # The name rides with its card and leaves the screen between two of them.
    nearest = round(position)
    item = entries[nearest % total]
    label = _name.fit(item.name if item else SERVICES_NAME, 380)
    drift = round((nearest - position) * 150)
    c.text(200 - _name.width(label) // 2 + drift, 186, label, _name)
    if footer:
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)), hints_for(entries[selected]))
    return c


def _card(c, item, services_icon, offset, phase, arrive):
    far, side = abs(offset), 1 if offset > 0 else -1
    focus = max(0.0, 1 - far)
    x = 200 + round(side * (122 * min(far, 1) + 98 * max(0, far - 1)) * (1 + 0.7 * (1 - arrive)))
    size = _SMALL + round((_BIG - _SMALL) * focus * (0.6 + 0.4 * arrive))
    left, top = x - size // 2, _CARD_Y - size // 2
    if left >= WIDTH or left + size <= 0:
        return
    light = focus > 0.5
    fx.plate(c, left, top, size, size, 18)
    if focus < 1:
        fx.plate(c, left + 2, top + 2, size - 4, size - 4, 16, focus)
    fx.icon(c, x, _CARD_Y + round(4 * focus), item.icon if item else services_icon,
            round(size * (0.52 + 0.12 * focus)), not light)
    if item:
        _badge(c, left + size - 12, top + 7 + round(4 * focus), item.state, phase, light)


def services(rows, bar, scroll, selected, footer=1.0):
    """`bar` and `scroll` are row numbers, fractional while they move."""
    c = Canvas()
    for n in range(max(0, floor(scroll)), min(len(rows), floor(scroll) + LIST_ROWS + 1)):
        y = _LIST_Y + round((n - scroll) * _ROW_H)
        service = rows[n]
        c.text(16, y + 16, _small.fit(service.unit.removesuffix(".service"), 150), _small)
        c.text(176, y + 16, _text.fit(service.description, 186), _text)
        if not service.closable:
            c.bitmap(369, y + 6, _LOCK)
    if rows:
        fx.invert(c, 6, _LIST_Y + round((bar - scroll) * _ROW_H), 380, _ROW_H, 8)
    c.rect(0, 0, WIDTH, _LIST_Y, ink=False)
    c.rect(0, _LIST_Y + LIST_ROWS * _ROW_H, WIDTH, 60, ink=False)
    _header(c, "Services", f"{len(rows)} running")
    if len(rows) > LIST_ROWS:
        track = LIST_ROWS * _ROW_H
        size = track * LIST_ROWS // len(rows)
        fx.plate(c, 392, _LIST_Y + round(track * scroll / len(rows)), 3, size, 1)
    if footer:
        can_close = rows and rows[selected].closable
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)),
               ([("print", "Close")] if can_close else []) + [("B", "Back")])
    return c


def toast(c, message, amount):
    width = _small.width(message) + 28
    fx.plate(c, 200 - width // 2, _FOOT_Y - 2 + round(44 * (1 - amount)), width, 20, 10)
    c.text(200 - width // 2 + 14, _FOOT_Y + 12 + round(44 * (1 - amount)), message, _small, ink=False)


def sheet(c, name, amount):
    """Ask before closing, on a sheet that rises over the dimmed screen."""
    fx.dim(c, 0.75 * amount)
    y = 98 + round(145 * (1 - amount))
    fx.plate(c, 20, y, 360, 160, 20)
    fx.plate(c, 22, y + 2, 356, 160, 18, 0)
    label = _name.fit(f"Close {name}?", 320)
    c.text(200 - _name.width(label) // 2, y + 44, label, _name)
    fx.plate(c, 60, y + 66, 134, 32, 16)
    c.text(127 - _small.width("A   Close") // 2, y + 86, "A   Close", _small, ink=False)
    fx.plate(c, 206, y + 66, 134, 32, 16)
    fx.plate(c, 208, y + 68, 130, 28, 14, 0)
    c.text(273 - _small.width("B   Cancel") // 2, y + 86, "B   Cancel", _small)


def opening(c, name, picture, amount, phase):
    """The card in focus grows until it fills the screen."""
    width = _BIG + round((WIDTH + 40 - _BIG) * amount)
    height = _BIG + round((280 - _BIG) * amount)
    fx.plate(c, 200 - width // 2, _CARD_Y - height // 2 + round(20 * amount), width, height, 18)
    fx.icon(c, 200, _CARD_Y + 4 - round(6 * amount), picture, 84 + round(12 * amount), ink=False)
    if amount > 0.8:
        label = _name.fit(name, 380)
        c.text(200 - _name.width(label) // 2, 172, label, _name, ink=False)
        for n in range(3):
            size = 7 if n == phase % 3 else 3
            fx.plate(c, 184 + n * 16 - size // 2, 192 - size // 2, size, size, size // 2, 0)

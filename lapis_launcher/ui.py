"""Screens and all on-screen text. Drawing only: no system access, no clock.

Positions and amounts arrive as fractions, so every screen can be drawn mid-motion.
"""

from dataclasses import dataclass
from math import floor

from . import fx
from .draw import HEIGHT, WIDTH, Canvas, Font

LOOP = 5            # with this many cards the carousel is endless
LIST_ROWS = 7
PHASES = 8          # frames in the looping details
# Ways to show the apps: name on screen, columns, and rows in view. Cards is a carousel.
THEMES = {"cards": ("Cards", 1, 1), "grid": ("Grid", 5, 2), "list": ("List", 1, 5)}

_CARD_Y, _BIG, _SMALL = 97, 132, 84
_LIST_Y, _ROW_H = 30, 23
_TILE, _TILE_X, _TILE_Y, _TILE_STEP_X, _TILE_STEP_Y = 68, 14, 28, 76, 70
_APP_Y, _APP_H = 30, 32
_FOOT_Y = 196       # the system toolbar starts at 215

_small = Font("LiberationSans-Bold.ttf", 12)
_text = Font("LiberationSans-Regular.ttf", 12)
_name = Font("LiberationSans-Bold.ttf", 20)
_brand = Font("LiberationSans-Bold.ttf", 15)
_title = Font("LiberationSans-Bold.ttf", 24)
_row = Font("LiberationSans-Regular.ttf", 17)
_hint = Font("LiberationSans-Regular.ttf", 14)
_key = Font("LiberationSans-Bold.ttf", 13)


@dataclass(frozen=True)
class Card:
    """A card of the launcher itself, after the apps."""
    name: str
    icon: tuple


SERVICES_NAME, SETTINGS_NAME = "Services", "Settings"
MESSAGES = {
    "closed": "Closing", "failed": "That failed. See the log", "no_window": "Running, no screen",
    "unreachable": "Press B to reach this app", "protected": "The system needs this service",
    "installing": "Updating", "install_failed": "Update failed. See the log",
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


def setting_rows(theme, state, current, checked):
    """The settings as (name, value, what A does, if anything)."""
    value = {"idle": "Check now", "checking": "Checking…", "current": "Up to date",
             "ready": f"{state.version} available", "blocked": f"{state.version}, use git pull",
             "failed": "Could not check", "install_failed": "Update failed"}
    return [("Theme", THEMES[theme][0], "Change"),
            ("Software update", value.get(state.status, "Updating…"),
             "Update" if state.status == "ready" else "Check"),
            ("Installed version", current, None), ("Last check", checked or "Never", None)]


def update_question(version):
    return f"Restart to update to {version}?"


def close_question(name):
    return f"Close {name}?"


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
    """What the buttons do to a card."""
    if isinstance(item, Card):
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


def carousel(items, cards, position, selected, phase=0, arrive=1.0, footer=1.0):
    """`cards` follow the apps. `position` is the card at the center; `arrive` < 1 spreads the cards out."""
    c = Canvas()
    entries = [*items, *cards]
    total = len(entries)
    _header(c, "Lapis", f"{sum(i.state == 'running' for i in items)} running")
    _pips(c, position, total)
    around = range(floor(position) - 2, floor(position) + 4)
    # Far cards first, so the one in focus ends on top.
    for n in sorted(around, key=lambda n: -abs(n - position)):
        if total < LOOP and not 0 <= n < total:
            continue
        _card(c, entries[n % total], n - position, phase, arrive)
    # The name rides with its card and leaves the screen between two of them.
    nearest = round(position)
    item = entries[nearest % total]
    label = _name.fit(item.name, 380)
    drift = round((nearest - position) * 150)
    c.text(200 - _name.width(label) // 2 + drift, 186, label, _name)
    if footer:
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)), hints_for(entries[selected]))
    return c


def _card(c, item, offset, phase, arrive):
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
    fx.icon(c, x, _CARD_Y + round(4 * focus), item.icon,
            round(size * (0.52 + 0.12 * focus)), not light)
    if not isinstance(item, Card):
        _badge(c, left + size - 12, top + 7 + round(4 * focus), item.state, phase, light)


def _scrollbar(c, y, track, scroll, shown, count):
    if count > shown:
        fx.plate(c, 392, y + round(track * scroll / count), 3, track * shown // count, 1)


def grid(items, cards, line, column, scroll, selected, phase=0, arrive=1.0, footer=1.0):
    """`line`, `column` and `scroll` place the highlight and the page, fractional in motion."""
    c = Canvas()
    entries = [*items, *cards]
    _, columns, shown = THEMES["grid"]
    first = max(0, floor(scroll)) * columns
    for n in range(first, min(len(entries), first + (shown + 1) * columns)):
        item = entries[n]
        x = _TILE_X + n % columns * _TILE_STEP_X
        # Tiles rise into place, each row a little behind the one above.
        y = _TILE_Y + round((n // columns - scroll) * (_TILE_STEP_Y + 50 * (1 - arrive))
                            + 30 * (1 - arrive))
        fx.icon(c, x + _TILE // 2, y + _TILE // 2 + 6, item.icon, 40)
        if not isinstance(item, Card):
            _badge(c, x + _TILE - 7, y + 5, item.state, phase, False)
    x, y, *_ = spot("grid", line, column, scroll)
    fx.invert(c, x, y, _TILE, _TILE, 14)
    bottom = _TILE_Y + shown * _TILE_STEP_Y
    c.rect(0, 0, WIDTH, _TILE_Y - 1, ink=False)
    c.rect(0, bottom, WIDTH, HEIGHT - bottom, ink=False)
    _header(c, "Lapis", f"{sum(i.state == 'running' for i in items)} running")
    _scrollbar(c, _TILE_Y, shown * _TILE_STEP_Y, scroll, shown, -(-len(entries) // columns))
    label = _name.fit(entries[selected].name, 380)
    c.text(200 - _name.width(label) // 2, 187, label, _name)
    if footer:
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)), hints_for(entries[selected]))
    return c


def app_list(items, cards, line, column, scroll, selected, phase=0, arrive=1.0, footer=1.0):
    c = Canvas()
    entries = [*items, *cards]
    shown = THEMES["list"][2]
    first = max(0, floor(scroll))
    for n in range(first, min(len(entries), first + shown + 1)):
        item = entries[n]
        y = _APP_Y + round((n - scroll) * (_APP_H + 24 * (1 - arrive)) + 24 * (1 - arrive))
        fx.icon(c, 32, y + _APP_H // 2, item.icon, 24)
        c.text(56, y + 22, _row.fit(item.name, 290), _row)
        if not isinstance(item, Card):
            _badge(c, 376, y + 10, item.state, phase, False)
    x, y, width, height, *_ = spot("list", line, column, scroll)
    fx.invert(c, x, y, width, height, 8)
    bottom = _APP_Y + shown * _APP_H
    c.rect(0, 0, WIDTH, _APP_Y, ink=False)
    c.rect(0, bottom, WIDTH, HEIGHT - bottom, ink=False)
    _header(c, "Lapis", f"{sum(i.state == 'running' for i in items)} running")
    _scrollbar(c, _APP_Y, shown * _APP_H, scroll, shown, len(entries))
    if footer:
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)), hints_for(entries[selected]))
    return c


def spot(theme, line, column, scroll):
    """Where the selected app is: x, y, width, height, then its icon's center and size."""
    if theme == "grid":
        x = _TILE_X + round(column * _TILE_STEP_X)
        y = _TILE_Y + round((line - scroll) * _TILE_STEP_Y)
        return x, y, _TILE, _TILE, x + _TILE // 2, y + _TILE // 2 + 6, 40
    if theme == "list":
        y = _APP_Y + round((line - scroll) * _APP_H)
        return 6, y, 380, _APP_H, 32, y + _APP_H // 2, 24
    return 200 - _BIG // 2, _CARD_Y - _BIG // 2, _BIG, _BIG, 200, _CARD_Y + 4, 84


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
    _scrollbar(c, _LIST_Y, LIST_ROWS * _ROW_H, scroll, LIST_ROWS, len(rows))
    if footer:
        can_close = rows and rows[selected].closable
        _chips(c, None, _FOOT_Y + round(40 * (1 - footer)),
               ([("print", "Close")] if can_close else []) + [("B", "Back")])
    return c


def _key_hint(c, x, y, key, label):
    """An outlined key and what it does."""
    width = max(21, _key.width(key) + 12)
    fx.plate(c, x, y, width, 21, 6)
    fx.plate(c, x + 1, y + 1, width - 2, 19, 5, 0)
    c.text(x + (width - _key.width(key)) // 2, y + 15, key, _key)
    c.text(x + width + 7, y + 15, label, _hint)


def settings(rows, bar, selected, footer=1.0):
    """`bar` is a row number, fractional while it moves."""
    c = Canvas()
    for n, knob in enumerate((7, 14, 9)):
        y = 20 + n * 8
        c.rect(16, y, 21, 1)
        fx.plate(c, 13 + knob, y - 2, 6, 5, 2)
    c.text(44, 37, SETTINGS_NAME, _title)
    c.text(382, 34, f"{selected + 1} / {len(rows)}", _hint, right=True)
    c.rect(16, 47, 368, 1)
    for n, (name, value, _) in enumerate(rows):
        c.text(22, 71 + n * 32, name, _row)
        c.text(375, 71 + n * 32, _row.fit(value, 200), _row, right=True)
    fx.invert(c, 10, 51 + round(bar * 32), 380, 29, 8)
    c.rect(16, 179, 368, 1)
    if footer:
        y = 188 + round(50 * (1 - footer))
        if action := rows[selected][2]:
            _key_hint(c, 16, y, "A", action)
        c.text(200 - _hint.width("↑ ↓ Select") // 2, y + 15, "↑ ↓ Select", _hint)
        _key_hint(c, 384 - 28 - _hint.width("Back"), y, "B", "Back")
    return c


def toast(c, message, amount):
    width = _small.width(message) + 28
    fx.plate(c, 200 - width // 2, _FOOT_Y - 2 + round(44 * (1 - amount)), width, 20, 10)
    c.text(200 - width // 2 + 14, _FOOT_Y + 12 + round(44 * (1 - amount)), message, _small, ink=False)


def sheet(c, question, yes, no, amount):
    """Ask before acting, on a sheet that rises over the dimmed screen."""
    fx.dim(c, 0.75 * amount)
    y = 98 + round(145 * (1 - amount))
    fx.plate(c, 20, y, 360, 160, 20)
    fx.plate(c, 22, y + 2, 356, 160, 18, 0)
    label = _name.fit(question, 336)
    c.text(200 - _name.width(label) // 2, y + 44, label, _name)
    fx.plate(c, 60, y + 66, 134, 32, 16)
    yes, no = f"A   {yes}", f"B   {no}"
    c.text(127 - _small.width(yes) // 2, y + 86, yes, _small, ink=False)
    fx.plate(c, 206, y + 66, 134, 32, 16)
    fx.plate(c, 208, y + 68, 130, 28, 14, 0)
    c.text(273 - _small.width(no) // 2, y + 86, no, _small)


def opening(c, name, picture, origin, amount, phase):
    """The app in focus grows from `origin`, its `spot()`, until it fills the screen."""
    full = (-20, -23, WIDTH + 40, 280, 200, _CARD_Y - 2, 96)
    x, y, width, height, icon_x, icon_y, size = (
        a + round((b - a) * amount) for a, b in zip(origin, full))
    fx.plate(c, x, y, width, height, 18)
    fx.icon(c, icon_x, icon_y, picture, size, ink=False)
    if amount > 0.8:
        label = _name.fit(name, 380)
        c.text(200 - _name.width(label) // 2, 172, label, _name, ink=False)
        for n in range(3):
            size = 7 if n == phase % 3 else 3
            fx.plate(c, 184 + n * 16 - size // 2, 192 - size // 2, size, size, size // 2, 0)

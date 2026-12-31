"""App launcher for the Lapis One built-in display."""

import argparse
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from gi.repository import GLib

from . import apps, fx, icons, system, ui, updates
from .draw import write_png
from .fx import Tween
from .settings import PATH, Settings
from .updates import __version__  # older versions read it here before updating to this one
from .window import HOME, Window

REFRESH = 3.0       # seconds between readings on display
REFRESH_FAST = 0.5  # right after opening or closing something
WATCH = 1.0         # seconds between checks behind another app
BOOT_GRACE = 60.0   # how long the launcher claims the screen after a boot
LOOP_STEP = 0.14     # seconds per frame of the looping details
LIVELY = 20.0       # they stop this long after the last input, to save power
CLICK_NOISE = 0.4   # a click on the sensor also reads as a swipe
OFFER_IDLE = 1.5    # an update waits for this pause in the input, so A is never a surprise


class Watcher:
    """Decides when a hidden launcher must come back to the front."""

    def __init__(self, boot_until=0.0):
        self.boot_until = boot_until
        self._front = None
        self._gone = False
        self._claimed = set()

    def update(self, now, mode, target, paths):
        if mode != "window":
            return False
        if target != HOME:
            self._front, self._gone = target, False
            # Other apps that start at boot open on top of the launcher.
            if now < self.boot_until and target not in self._claimed:
                self._claimed.add(target)
                return True
            return False
        if self._front is None:
            return False
        if self._front in paths:
            self._front = None  # the user chose Home; leave them there
            return False
        # The app on display ended. Wait one check: it may only be reopening its window.
        if not self._gone:
            self._gone = True
            return False
        self._front, self._gone = None, False
        return True


class Launcher:
    """State, input and motion. `frame()` draws the current moment."""

    def __init__(self, call, clock=time.monotonic, settings=None):
        self._call, self._clock = call, clock
        self.settings = settings or Settings()
        self.items, self.services = [], []
        self.selected = 0
        self.service = None  # selected row while the service list is open
        self.setting = None  # selected row while the settings are open
        self.asking = None   # item, service or update waiting for confirmation
        self.message, self._message_until = "", 0.0
        self.opening, self._opening_until = None, 0.0
        self._fast_until = self._read_at = self._ignore_swipes = 0.0
        self._errors = None
        self._cards = (ui.Card(ui.SERVICES_NAME, icons.load("list")),
                       ui.Card(ui.SETTINGS_NAME, icons.load("settings")))
        self.updates = updates.Updater()
        self._update, self._offer = self.updates.state, False
        self._input_at = 0.0
        self._pool, self._job = ThreadPoolExecutor(1), None
        self._cache, self._lively_until = {}, 0.0
        # What moves: carousel, list highlight and scroll, and how far in each layer is.
        self._position, self._bar, self._scroll = Tween(), Tween(), Tween()
        self._page, self._sheet, self._toast = Tween(), Tween(), Tween()
        self._zoom, self._arrive = Tween(), Tween(1.0)
        # The highlight and the scroll of the grid and the list.
        self._line, self._column, self._shelf = Tween(), Tween(), Tween()
        self._tweens = (self._position, self._bar, self._scroll, self._page, self._sheet,
                        self._toast, self._zoom, self._arrive, self._line, self._column, self._shelf)
        self._sheet_text, self._shown_message = ("", "", ""), ""
        self._shows_settings = False  # which page `_page` brings in

    # Reading the system

    def refresh(self, wait=False):
        """Read in the background, so that motion never stalls, and take what is ready."""
        now = self._clock()
        if self._job is None and (wait or now >= self._read_at and not self.moving(now)):
            self._job = self._pool.submit(self._read)
        if self._job is None or not (wait or self._job.done()):
            return
        job, self._job = self._job, None
        self._read_at = now + (REFRESH_FAST if now < self._fast_until else REFRESH)
        try:
            items, services, errors = job.result()
        except (GLib.Error, RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
            print("refresh:", e, flush=True)
            return
        if errors != self._errors:
            for error in errors:
                print("manifest:", error, flush=True)
            self._errors = errors
        self.show(items, services)

    def _read(self):
        found, errors = apps.load_all()
        user, whole = system.read_units()
        windows = system.read_windows(self._call)
        return system.build_items(found, user, windows), system.build_services(user, whole), errors

    def show(self, items, services):
        """Take new lists, keeping the selected entries in place."""
        if (items, services) == (self.items, self.services):
            return
        self._cache.clear()
        first = not self.items
        card = -1 if first else self.selected - len(self.items)  # one of ours, not an app
        key = None if card >= 0 or first else self.items[self.selected].key
        unit = self.services[self.service].unit if self.service is not None and self.services else None
        count = len(self.items)
        self.items, self.services = items, services
        keys = [i.key for i in items]
        before = self.selected
        if card >= 0:
            self.selected = len(keys) + card
        else:
            self.selected = keys.index(key) if key in keys else min(self.selected, len(keys))
        if len(items) != count or self.selected != before:
            self._settle()
        if self.service is not None:
            units = [s.unit for s in services]
            self.service = units.index(unit) if unit in units \
                else max(0, min(self.service, len(units) - 1))
            self._bar.jump(self.service)
            self._scroll.jump(self._scroll_target())

    # Updates

    def poll_updates(self, visible=True):
        """Check on schedule, even behind another app, but only ask while on display."""
        now = self._clock()
        if not self.asking:
            self.updates.tick()
        state = self.updates.state
        if state is not self._update:
            self._update, self._offer = state, state.status == "ready"
            self._cache.clear()
            if state.status == "install_failed":
                self._notify("install_failed")
        if visible and self._offer and not (self.opening or self.asking or self.message
                                            or self.moving(now)
                                            or now < self._input_at + OFFER_IDLE):
            self._ask_update()

    def _ask_update(self):
        self._offer = False
        self._ask(self._update, ui.update_question(self._update.version), "Restart", "Later")

    def _setting_rows(self):
        checked = self.updates.checked
        return ui.setting_rows(self.settings.theme, self._update, self.updates.current,
                               checked and time.strftime("%b %-d, %H:%M", time.localtime(checked)))

    # Motion

    def moving(self, now):
        return any(t.moving(now) for t in self._tweens)

    def pause(self, now):
        """Seconds the main loop may wait before the next frame is due."""
        if self.moving(now):
            return 0.02
        return LOOP_STEP if self.opening or now < self._lively_until else 0.25

    def arrive(self):
        """Play the entrance; the launcher just came on display."""
        now = self._clock()
        self.opening = None
        self._zoom.jump(0.0)
        self._arrive.jump(0.0)
        self._arrive.to(1.0, now, 0.45)
        self._lively_until = now + LIVELY
        self._read_at = 0.0
        self._cache.clear()

    def _tick(self, now):
        if self.message and now >= self._message_until:
            self.message = ""
            self._toast.to(0.0, now, 0.2)
        if self.opening and now >= self._opening_until and self._zoom.target:
            self._zoom.to(0.0, now, 0.25)  # nothing came up; go back to the cards
        if self.opening and not self._zoom.target and not self._zoom.moving(now):
            self.opening = None
            self._cache.clear()

    def _settle(self):
        """Put the apps where the selection is, without motion."""
        self._position.jump(self.selected)
        for tween, target in self._focus():
            tween.jump(target)

    def _focus(self):
        """Where the highlight and the scroll of the grid and the list belong."""
        _, columns, shown = ui.THEMES[self.settings.theme]
        line, column = divmod(self.selected, columns)
        lines = -(-(len(self.items) + len(self._cards)) // columns)
        return ((self._line, line), (self._column, column),
                (self._shelf, max(0, min(line - shown // 2, lines - shown))))

    def _scroll_target(self):
        return max(0, min(self.service - ui.LIST_ROWS // 2, len(self.services) - ui.LIST_ROWS))

    # Input

    def _say(self, result):
        now = self._clock()
        self._read_at, self._fast_until = now + 0.3, now + 6
        if result == "opened":
            self.opening, self._opening_until = self.items[self.selected], now + 2.5
            self._zoom.to(1.0, now, 0.3)
        else:
            self._notify(result)

    def _notify(self, message):
        now = self._clock()
        self.message, self._message_until = ui.MESSAGES[message], now + 2
        self._toast.to(1.0, now, 0.25)

    def _ask(self, target, question, yes="Close", no="Cancel"):
        self.asking, self._sheet_text = target, (question, yes, no)
        self._sheet.to(1.0, self._clock(), 0.28)

    def handle(self, name):
        now = self._clock()
        self._cache.clear()
        self._lively_until = now + LIVELY
        self._input_at = now
        if name == "button":
            self._ignore_swipes = now + CLICK_NOISE
        elif name in ("up", "down", "left", "right") and now < self._ignore_swipes:
            return
        if self.opening or self.updates.state.status in ("installing", "installed"):
            return
        if self.asking:
            if name not in ("a", "b"):
                return
            target, self.asking = self.asking, None
            if name == "a" and isinstance(target, updates.State):
                self.updates.install()
                self._notify("installing")
            elif name == "a":
                done = system.close_service(target.unit) if isinstance(target, system.Service) \
                    else system.close_item(target)
                self._say("closed" if done else "failed")
            self._sheet.to(0.0, self._clock(), 0.2)
        elif self.service is not None:
            self._handle_services(name)
        elif self.setting is not None:
            self._handle_settings(name)
        else:
            self._handle_cards(name)

    def _handle_cards(self, name):
        now = self._clock()
        item = self.items[self.selected] if self.selected < len(self.items) else None
        if self.settings.theme != "cards" and name in ("up", "down", "left", "right"):
            self._move(name)
        elif name in ("left", "right"):
            total = len(self.items) + len(self._cards)
            target = round(self._position.target) + (1 if name == "right" else -1)
            if total >= ui.LOOP or 0 <= target < total:
                self.selected = target % total
                self._position.to(target, now, 0.32)
            else:  # the end of a short row pushes back
                edge = self._position.target
                self._position.jump(edge + (target - edge) * 0.18)
                self._position.to(edge, now, 0.25)
        elif name == "down" or name == "a" and self.selected == len(self.items):
            self._shows_settings = False
            self.service = 0
            self._bar.jump(0)
            self._scroll.jump(0)
            self._page.to(1.0, now, 0.32)
        elif name == "up" or name == "a" and item is None:
            self._shows_settings = True
            self.setting = 0
            self._bar.jump(0)
            self._page.to(1.0, now, 0.32)
        elif name == "a":
            self._say(system.open_item(item))
        elif name == "button" and item and item.state in ("running", "starting"):
            self._ask(item, ui.close_question(item.name))

    def _move(self, name):
        """Swipes in the grid and the list. Both are endless."""
        columns = ui.THEMES[self.settings.theme][1]
        total = len(self.items) + len(self._cards)
        if columns == 1 and name in ("left", "right"):
            return
        if columns == 1 or name in ("left", "right"):
            self.selected = (self.selected + (1 if name in ("right", "down") else -1)) % total
        else:
            line, column = divmod(self.selected, columns)
            line = (line + (1 if name == "down" else -1)) % -(-total // columns)
            self.selected = min(line * columns + column, total - 1)  # the last row may be short
        for tween, target in self._focus():
            tween.to(target, self._clock(), 0.2)

    def _handle_services(self, name):
        now = self._clock()
        if name in ("b", "left"):
            self.service = None
            self._page.to(0.0, now, 0.28)
        elif name in ("up", "down"):
            step = 1 if name == "down" else -1
            self.service = max(0, min(self.service + step, len(self.services) - 1))
            self._bar.to(self.service, now, 0.18)
            self._scroll.to(self._scroll_target(), now, 0.22)
        elif name == "button" and self.services:
            service = self.services[self.service]
            if service.closable:
                self._ask(service, ui.close_question(service.unit.removesuffix(".service")))
            else:
                self._say("protected")

    def _handle_settings(self, name):
        now = self._clock()
        if name in ("b", "left"):
            self.setting = None
            self._page.to(0.0, now, 0.28)
        elif name in ("up", "down"):
            step = 1 if name == "down" else -1
            self.setting = max(0, min(self.setting + step, len(self._setting_rows()) - 1))
            self._bar.to(self.setting, now, 0.18)
        elif name == "a" and self.setting == 0:
            self.settings.next_theme()
            self._settle()
        elif name == "a" and self.setting == 1:
            self.poll_updates(visible=False)  # act on what is on the screen now
            if self._update.status == "ready":
                self._ask_update()
            else:
                self.updates.check()

    @property
    def handles_back(self):
        return any(open_ is not None for open_ in (self.asking, self.service, self.setting))

    # Drawing

    def frame(self):
        """The screen right now, ready to send."""
        now = self._clock()
        self._tick(now)
        lively = self.opening or now < self._lively_until
        phase = int(now / LOOP_STEP) % ui.PHASES if lively else 0
        if self.moving(now):
            self._cache.clear()
            return self._draw(now, phase)
        # At rest only the looping details change, so each of their frames is drawn once.
        if phase not in self._cache:
            self._cache[phase] = self._draw(now, phase)
        return self._cache[phase]

    def _draw(self, now, phase):
        page, toast = self._page.at(now), self._toast.at(now)
        theme = self.settings.theme
        place = self._line.at(now), self._column.at(now), self._shelf.at(now)
        c = other = None
        if page < 1:
            rest = self.selected, phase, self._arrive.at(now), 1 - toast
            if theme == "cards":
                c = ui.carousel(self.items, self._cards, self._position.at(now), *rest)
            else:
                draw = ui.grid if theme == "grid" else ui.app_list
                c = draw(self.items, self._cards, *place, *rest)
        if page > 0 and self._shows_settings:
            other = ui.settings(self._setting_rows(), self._bar.at(now), self.setting or 0,
                                1 - toast)
        elif page > 0:
            other = ui.services(self.services, self._bar.at(now), self._scroll.at(now),
                                self.service or 0, 1 - toast)
        if c and other:
            fx.slide(c, other, page)
        c = c or other
        if toast > 0:
            self._shown_message = self.message or self._shown_message
            ui.toast(c, self._shown_message, toast)
        if self._sheet.at(now) > 0:
            ui.sheet(c, *self._sheet_text, self._sheet.at(now))
        if self.opening:
            ui.opening(c, self.opening.name, self.opening.icon, ui.spot(theme, *place),
                       self._zoom.at(now), phase)
        return c.to_wire(dark=True)


def run():
    window = Window("Launcher", "startOver")
    launcher = Launcher(window.call, settings=Settings(PATH))
    with open("/proc/uptime") as f:
        booting = float(f.read().split()[0]) < 180
    watcher = Watcher(time.monotonic() + BOOT_GRACE if booting else 0.0)
    shown, answer = None, False
    launcher.refresh(wait=True)
    while True:
        inputs = window.wait(launcher.pause(time.monotonic()) if window.visible else WATCH)
        if not window.visible:
            shown = None
            launcher.poll_updates(visible=False)
            if window.path:
                try:
                    _, mode, target, *_ = window.call("GetPresentationState")
                    paths = {w[0] for w in window.call("ListWindows")[0]}
                except GLib.Error:
                    continue
                if watcher.update(time.monotonic(), mode, target, paths):
                    window.raise_()
            continue
        if shown is None and not answer:
            launcher.arrive()
            answer = True
        for name in inputs:
            watcher.boot_until = 0.0  # the user is in charge now
            launcher.handle(name)
            answer = True
        launcher.refresh()
        launcher.poll_updates()
        if launcher.updates.state.status == "installed":
            updates.restart()
        if window.ready:
            wire = launcher.frame()
            # Every input gets a frame, or the system stops sending them.
            if (answer or wire != shown) and window.submit(wire, launcher.handles_back):
                shown, answer = wire, False


def main():
    parser = argparse.ArgumentParser(prog="lapis_launcher", description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate the app manifests and exit")
    parser.add_argument("--snapshot", metavar="PNG", help="save the current screen and exit")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    if args.check:
        found, errors = apps.load_all()
        for app in found:
            print(f"ok     {app.id}: {app.name} ({app.unit})")
        for error in errors:
            print(f"error  {error}")
        return 1 if errors else 0
    if args.snapshot:
        launcher = Launcher(Window("Launcher", "startOver").call, settings=Settings(PATH))
        launcher.refresh(wait=True)
        write_png(args.snapshot, launcher.frame(), scale=2)
        return 0
    return run()


if __name__ == "__main__":
    sys.exit(main())

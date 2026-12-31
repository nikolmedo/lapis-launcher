import contextlib
import io
import itertools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lapis_launcher import apps, icons, system, ui
from lapis_launcher.__main__ import Launcher, Watcher
from lapis_launcher.settings import Settings
from lapis_launcher.window import HOME


def unit(name, active="active", sub="running"):
    return {"unit": name, "active": active, "sub": sub, "description": name}


def make_app(ident, **extra):
    return apps.App(ident, ident.title(), tuple(icons.load("code")), f"{ident}.service", **extra)


class Manifests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def test_broken_manifest_does_not_hide_the_others(self):
        (self.dir / "good.toml").write_text('name = "Good"\nunit = "good.service"')
        for name, text in {"syntax": "name =", "both": 'name="x"\nunit="a.service"\ncommand=["a"]',
                           "typo": 'name="x"\nunit="a.service"\nicno="code"',
                           "icon": 'name="x"\nunit="a.service"\nicon="nope"',
                           "png": 'name="x"\nunit="a.service"\nicon="nope.png"',
                           "option": 'name="x"\nunit="--now.service"'}.items():
            (self.dir / f"{name}.toml").write_text(text)
        found, errors = apps.load_all(self.dir)
        self.assertEqual([a.id for a in found], ["good"])
        self.assertEqual(len(errors), 6)

    def test_linked_manifest_finds_its_icon(self):
        repo, target = self.dir / "repo", self.dir / "apps"
        repo.mkdir()
        target.mkdir()
        (repo / "icon.txt").write_text("#.\n.#")
        (repo / "x.toml").write_text('name="X"\ncommand=["true"]\nicon="icon.txt"')
        (target / "x.toml").symlink_to(repo / "x.toml")
        found, errors = apps.load_all(target)
        self.assertEqual(errors, [])
        self.assertEqual(found[0].unit, "launcher-app-x.service")

    def test_icons_are_always_full_size(self):
        (self.dir / "wide.txt").write_text("#" * 100 + "\n" + "#" * 100)
        for name in ("monitor", "wide.txt"):
            icon = icons.load(name, self.dir)
            self.assertEqual({len(row) for row in icon} | {len(icon)}, {icons.SIZE})


class Items(unittest.TestCase):
    def test_states_and_unclaimed_windows(self):
        windows = [system.Win("/w1", 10, "One", "code", "one.service"),
                   system.Win("/w2", 11, "Loose", "nope", "")]
        items = system.build_items([make_app("one"), make_app("two"), make_app("bad")],
                                   [unit("one.service"), unit("bad.service", "failed", "failed")],
                                   windows)
        self.assertEqual([(i.name, i.state) for i in items],
                         [("One", "running"), ("Two", "stopped"), ("Bad", "failed"),
                          ("Loose", "running")])
        self.assertEqual(items[0].win.pid, 10)

    def test_only_safe_user_services_can_be_closed(self):
        rows = system.build_services(
            [unit("pipewire.service"), unit("lapis-terminal.service"), unit("mine.service")],
            [unit("ssh.service")])
        self.assertEqual([(s.unit, s.closable) for s in rows],
                         [("mine.service", True), ("pipewire.service", False),
                          ("lapis-terminal.service", False), ("ssh.service", False)])

    def test_window_in_a_shared_unit_is_not_restarted(self):
        win = system.Win("/w", 50, "Loose", "code", "lapis-terminal.service")
        item = system.Item("/w", "Loose", (), "running", "", win)
        with mock.patch.object(system, "_systemctl") as systemctl:
            self.assertEqual(system.open_item(item), "unreachable")
            with mock.patch("os.kill") as kill:
                system.close_item(item)
        systemctl.assert_not_called()
        kill.assert_called_once()

    def test_signal_is_not_sent_without_a_handler(self):
        win = system.Win("/w", 50, "One", "code", "one.service")
        item = system.Item("one", "One", (), "running", "one.service", win,
                           make_app("one", raises=True))
        with mock.patch.object(system, "_catches_usr1", return_value=False), \
                mock.patch("os.kill") as kill, \
                mock.patch.object(system, "_systemctl") as systemctl:
            systemctl.return_value.returncode = 0
            self.assertEqual(system.open_item(item), "opened")
        kill.assert_not_called()
        systemctl.assert_called_once_with("restart", "--no-block", "one.service")


class Watching(unittest.TestCase):
    def test_returns_when_the_front_app_ends(self):
        w = Watcher()
        self.assertFalse(w.update(0, "window", "/a", {"/a"}))
        self.assertFalse(w.update(1, "window", HOME, set()))
        self.assertTrue(w.update(2, "window", HOME, set()))
        self.assertFalse(w.update(3, "window", HOME, set()))

    def test_ignores_an_app_reopening_its_window(self):
        w = Watcher()
        w.update(0, "window", "/a1", {"/a1"})
        self.assertFalse(w.update(1, "window", HOME, set()))
        self.assertFalse(w.update(2, "window", "/a2", {"/a2"}))

    def test_leaves_the_user_in_home(self):
        w = Watcher()
        w.update(0, "window", "/a", {"/a"})
        self.assertFalse(w.update(1, "window", HOME, {"/a"}))
        self.assertFalse(w.update(2, "window", HOME, set()))
        self.assertFalse(w.update(3, "window", HOME, set()))

    def test_claims_the_screen_once_per_app_after_boot(self):
        w = Watcher(boot_until=60)
        self.assertTrue(w.update(5, "window", "/a", {"/a"}))
        self.assertFalse(w.update(6, "window", "/a", {"/a"}))
        self.assertFalse(w.update(61, "window", "/b", {"/b"}))


class Choices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new" / "settings.json"

    def test_theme_is_remembered(self):
        Settings(self.path).next_theme()
        self.assertEqual(Settings(self.path).theme, "grid")

    def test_a_bad_file_falls_back(self):
        self.path.parent.mkdir()
        for text in ("{", "[]", "3", '{"theme": "nope"}', '{"theme": []}'):
            self.path.write_text(text)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(Settings(self.path).theme, "cards")


class Navigation(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.launcher = Launcher(None, clock=lambda: self.now)
        self.fill(5)

    def fill(self, count):
        self.launcher.show(
            system.build_items([make_app(f"app{n}") for n in range(count)],
                               [unit("app0.service")], []),
            system.build_services([unit("mine.service")], [unit("ssh.service")]))

    def press(self, *names):
        for name in names:
            self.launcher.handle(name)
            self.now += 1

    def test_long_carousel_is_endless(self):
        self.press("left")
        self.assertEqual(self.launcher.selected, 6)
        self.press("right", "right")
        self.assertEqual(self.launcher.selected, 1)

    def test_short_carousel_stops_at_the_ends(self):
        self.fill(1)
        self.press("left")
        self.assertEqual(self.launcher.selected, 0)
        self.press("right", "right", "right")
        self.assertEqual(self.launcher.selected, 2)

    def test_selection_follows_its_app_when_the_list_changes(self):
        self.press("right", "right")
        self.launcher.show(self.launcher.items[1:], self.launcher.services)
        self.assertEqual(self.launcher.items[self.launcher.selected].key, "app2")

    def test_close_needs_confirmation(self):
        with mock.patch.object(system, "close_item", return_value=True) as close:
            self.press("button", "b")
            close.assert_not_called()
            self.assertIsNone(self.launcher.asking)
            self.press("button", "a")
            close.assert_called_once()

    def test_system_services_cannot_be_closed(self):
        self.press("down", "down", "button")
        self.assertIsNone(self.launcher.asking)
        self.assertEqual(self.launcher.message, ui.MESSAGES["protected"])
        self.press("b")
        self.assertIsNone(self.launcher.service)

    def use(self, theme):
        self.press("up")
        while self.launcher.settings.theme != theme:
            self.press("a")
        self.press("b")

    def test_grid_moves_in_both_directions(self):
        self.use("grid")  # 5 apps, then Services and Settings on a second row
        for name, selected in (("right", 1), ("down", 6), ("down", 1), ("left", 0), ("left", 6),
                               ("up", 1), ("right", 2), ("right", 3), ("down", 6)):
            self.press(name)
            self.assertEqual(self.launcher.selected, selected, name)
        self.press("a")
        self.assertEqual(self.launcher.setting, 0)

    def test_list_is_endless(self):
        self.use("list")
        self.press("up")
        self.assertEqual(self.launcher.selected, 6)
        self.press("down", "down", "left", "right")
        self.assertEqual(self.launcher.selected, 1)

    def test_opens_the_selected_app_in_every_theme(self):
        for theme in ui.THEMES:
            self.launcher.settings.theme, self.launcher.selected = theme, 2
            self.launcher.opening = None
            with mock.patch.object(system, "open_item", return_value="failed") as opened:
                self.press("a")
            self.assertEqual(opened.call_args[0][0].key, "app2")

    def test_opening_returns_to_the_cards_if_nothing_comes_up(self):
        with mock.patch.object(system, "open_item", return_value="opened") as opened:
            self.press("a", "a")
        opened.assert_called_once()
        for _ in range(4):
            self.now += 1
            self.launcher.frame()
        self.assertIsNone(self.launcher.opening)

    def test_motion_ends_and_details_stop(self):
        self.press("right")
        self.assertEqual(self.launcher.pause(self.now - 0.9), 0.02)
        self.assertGreater(self.launcher.pause(self.now), 0.1)
        self.now += 60
        still = self.launcher.frame()
        self.now += 0.5
        self.assertIs(self.launcher.frame(), still)

    def test_every_moment_draws(self):
        def play():
            for _ in range(12):
                self.now += 0.05
                self.assertEqual(len(self.launcher.frame()), 12000)
        with mock.patch.object(system, "open_item", return_value="opened"):
            for count, theme in itertools.product((0, 1, 5, 30), ui.THEMES):
                self.launcher.settings.theme = theme
                self.fill(count)
                self.launcher._settle()
                self.launcher.arrive()
                for name in ("right", "left", "left", "button", "b", "down", "down", "button",
                             "b", "b", "up", "down", "b", "right", "a"):
                    self.launcher.handle(name)
                    play()
        self.launcher.show([], [])
        self.launcher.opening, self.launcher.service = None, 0
        for name in ("button", "down", "up"):
            self.launcher.handle(name)
            play()


if __name__ == "__main__":
    unittest.main()

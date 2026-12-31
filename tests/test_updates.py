import contextlib
import io
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from lapis_launcher import system, ui, updates
from lapis_launcher.__main__ import Launcher
from lapis_launcher.updates import State


def git(folder, *args):
    return subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        check=True, capture_output=True, text=True).stdout.strip()


class Versions(unittest.TestCase):
    def test_compared_as_numbers(self):
        self.assertGreater(updates.parse("v1.10.0"), updates.parse("1.9.3"))
        for bad in ("1.2", "v1.2.3-rc1", "--upload-pack=x", "1.2.3\n", ""):
            with self.assertRaises(ValueError):
                updates.parse(bad)

    def test_this_version_is_valid(self):
        updates.parse(updates.__version__)

    def test_no_release_yet(self):
        error = urllib.error.HTTPError("", 404, "Not Found", {}, None)
        self.addCleanup(error.close)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.assertEqual(updates.latest(), "")


class Clone(unittest.TestCase):
    """A real repository with a release, and a clone one version behind."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.origin, self.clone = Path(folder.name) / "origin", Path(folder.name) / "clone"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main")
        self.commit("1.0.0")
        git(Path(folder.name), "clone", "-q", str(self.origin), str(self.clone))
        for name, value in (("ROOT", self.clone), ("_REMOTE", str(self.origin))):
            patch = mock.patch.object(updates, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def commit(self, version, main="from .updates import __version__\n"):
        package = self.origin / "lapis_launcher"
        package.mkdir(exist_ok=True)
        (package / "__init__.py").touch()
        (package / "updates.py").write_text(Path(updates.__file__).read_text())
        (package / "__main__.py").write_text(f"# {version}\n{main}")
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "-m", version)
        git(self.origin, "tag", f"v{version}")

    def installed(self):
        """What a launcher started from the clone says it is."""
        return subprocess.run(
            [sys.executable, "-Bc", "from lapis_launcher.updates import __version__ as v; print(v)"],
            cwd=self.clone, check=True, capture_output=True, text=True).stdout.strip()

    def test_download_waits_for_install(self):
        self.commit("1.1.0")
        updates.download("1.1.0")
        self.assertEqual(self.installed(), "1.0.0")
        updates.install("1.1.0")
        self.assertEqual(self.installed(), "1.1.0")
        self.assertEqual(git(self.clone, "symbolic-ref", "--short", "HEAD"), "main")

    def test_a_release_that_does_not_start_is_undone(self):
        self.commit("1.1.0", "import missing_module\n")
        updates.download("1.1.0")
        with self.assertRaises(RuntimeError):
            updates.install("1.1.0")
        self.assertEqual(self.installed(), "1.0.0")
        self.assertEqual(git(self.clone, "status", "--porcelain", "--untracked-files=no"), "")

    def test_local_work_is_never_touched(self):
        self.commit("1.1.0")
        file = self.clone / "lapis_launcher/__main__.py"
        original = file.read_text()
        file.write_text("# mine\n")
        with self.assertRaises(updates.Blocked):
            updates.download("1.1.0")
        self.assertEqual(file.read_text(), "# mine\n")
        git(self.clone, "commit", "-qam", "mine")
        with self.assertRaises(updates.Blocked):
            updates.download("1.1.0")
        git(self.clone, "reset", "-q", "--hard", "origin/main")
        self.assertEqual(file.read_text(), original)
        git(self.clone, "switch", "-qc", "feature")
        with self.assertRaises(updates.Blocked):
            updates.download("1.1.0")

    def test_version_is_the_highest_release_in_the_history(self):
        for tag in ("v1.10.0", "v1.9.0", "v2.0.0-rc1", "vacation"):
            git(self.clone, "tag", tag)
        self.assertEqual(updates.installed(), "1.10.0")
        with mock.patch.object(updates, "ROOT", self.clone / "lapis_launcher"):
            self.assertEqual(updates.installed(), "0.0.0")

    def test_not_a_clone(self):
        with mock.patch.object(updates, "ROOT", self.clone / "lapis_launcher"), \
                self.assertRaises(updates.Blocked):
            updates.download("1.1.0")


class Schedule(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.updater = updates.Updater("1.0.0", clock=lambda: self.now)

    def tick(self, **latest):
        """One tick, waiting for its thread. Returns whether it asked GitHub."""
        with mock.patch.object(updates, "latest", **latest) as asked, \
                mock.patch.object(updates, "download"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.updater.tick()
            limit = time.monotonic() + 5
            while self.updater.busy and time.monotonic() < limit:
                time.sleep(0.005)
        return asked.called

    def test_at_the_start_and_then_daily(self):
        self.assertTrue(self.tick(return_value="1.0.0"))
        self.assertEqual(self.updater.state.status, "current")
        self.now = updates.EVERY - 1
        self.assertFalse(self.tick(return_value="1.1.0"))
        self.now = updates.EVERY
        self.assertTrue(self.tick(return_value="1.1.0"))
        self.assertEqual((self.updater.state.status, self.updater.state.version), ("ready", "1.1.0"))

    def test_failure_retries_soon(self):
        self.assertTrue(self.tick(side_effect=OSError("no network")))
        self.assertEqual(self.updater.state.status, "failed")
        self.assertIsNone(self.updater.checked)
        self.now = updates.RETRY
        self.assertTrue(self.tick(return_value=""))
        self.assertEqual(self.updater.state.status, "current")


class Asking(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.launcher = Launcher(None, clock=lambda: self.now)
        self.launcher.show([], [system.Service("a.service", "", True)])
        self.updater = self.launcher.updates = updates.Updater("1.0.0")
        for name in ("tick", "check", "install"):
            setattr(self.updater, name, mock.Mock())

    def publish(self, status, version="1.1.0", visible=True):
        self.updater.state = State(status, version)
        self.launcher.poll_updates(visible)

    def press(self, *names):
        for name in names:
            self.launcher.handle(name)
            self.now += 1

    def test_installs_only_after_a_yes(self):
        self.publish("ready")
        self.assertIs(self.launcher.asking, self.updater.state)
        self.press("b")
        self.updater.install.assert_not_called()
        self.launcher.poll_updates()
        self.assertIsNone(self.launcher.asking)  # "Later" is not asked again right away
        self.now += updates.EVERY
        self.publish("ready")
        self.press("a")
        self.updater.install.assert_called_once()

    def test_waits_until_the_launcher_is_shown_and_idle(self):
        self.publish("ready", visible=False)
        self.assertIsNone(self.launcher.asking)
        self.launcher.handle("right")
        self.launcher.poll_updates()
        self.assertIsNone(self.launcher.asking)
        self.now += 2
        self.launcher.poll_updates()
        self.assertIsNotNone(self.launcher.asking)

    def test_settings_check_and_update(self):
        self.press("up", "down", "a")
        self.updater.check.assert_called_once()
        self.press("down", "a")
        self.updater.check.assert_called_once()  # the other rows only inform
        self.press("up")
        self.publish("ready", visible=False)
        self.press("a")
        self.assertIs(self.launcher.asking, self.updater.state)
        self.press("b", "b")
        self.assertIsNone(self.launcher.setting)
        self.assertFalse(self.launcher.handles_back)

    def test_settings_card_and_every_status_draw(self):
        self.press("right", "a")
        self.assertEqual(self.launcher.setting, 0)
        for status in ("idle", "checking", "current", "ready", "blocked", "failed", "installing",
                       "install_failed", "installed"):
            self.publish(status, visible=False)
            self.now += 5
            self.assertEqual(len(self.launcher.frame()), 12000)

    def test_failed_install_is_reported(self):
        self.publish("install_failed")
        self.assertEqual(self.launcher.message, ui.MESSAGES["install_failed"])


if __name__ == "__main__":
    unittest.main()

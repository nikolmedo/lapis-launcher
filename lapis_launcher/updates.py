"""Finds new releases on GitHub, downloads them and installs them on this git clone."""

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPO = "nikolmedo/lapis-launcher"
ROOT = Path(__file__).resolve().parent.parent
EVERY = 24 * 3600.0
RETRY = 300.0  # after a failed check; at boot the network is not ready yet

_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
_REMOTE = f"https://github.com/{REPO}.git"
_BRANCH = "main"
_ERRORS = (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError)


class Blocked(Exception):
    """This copy has work of its own that an update could disturb."""


@dataclass(frozen=True, eq=False)
class State:
    # idle, checking, current, ready, blocked, failed, installing, install_failed, installed
    status: str = "idle"
    version: str = ""


def parse(version):
    """'1.2.3' or 'v1.2.3' as numbers. Anything else is an error, so it is safe in a command."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version, re.ASCII)
    if not found:
        raise ValueError(f"not a version: {version!r}")
    return tuple(map(int, found.groups()))


def latest():
    """The newest published version, or '' before the first release."""
    request = urllib.request.Request(_LATEST, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "lapis-launcher"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            tag = json.load(response)["tag_name"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise
    return ".".join(map(str, parse(tag)))


def _git(*args, check=True):
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                            timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if check and result.returncode:
        raise RuntimeError(f"git {args[0]}: {result.stderr.strip()}")
    return result


def installed():
    """The newest version tag in this clone's history. No file holds the number."""
    try:
        if (ROOT / ".git").exists():
            tags = _git("tag", "--merged", "HEAD", "--list", "v*").stdout.split()
            versions = [parse(t) for t in tags if re.fullmatch(r"v\d+\.\d+\.\d+", t, re.ASCII)]
            if versions:
                return ".".join(map(str, max(versions)))
    except _ERRORS as e:
        print("version:", e, flush=True)
    return "0.0.0"


__version__ = installed()  # read once: the clone may move on while this process runs


def _tag(version):
    return f"refs/tags/v{version}"


def _check_clone():
    if not (ROOT / ".git").exists():
        raise Blocked("not a git clone")
    branch = _git("symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    if branch not in ("", _BRANCH):
        raise Blocked(f"on branch {branch}")
    if _git("status", "--porcelain", "--untracked-files=no").stdout:
        raise Blocked("uncommitted changes")


def download(version):
    """Fetch a release without touching the files in use."""
    _check_clone()
    tag = _tag(version)
    _git("fetch", "--quiet", "--no-tags", _REMOTE, f"{tag}:{tag}")
    commit = f"{tag}^{{commit}}"
    if _git("merge-base", "--is-ancestor", "HEAD", commit, check=False).returncode \
            and _git("merge-base", "--is-ancestor", commit, "HEAD", check=False).returncode:
        raise Blocked("local commits")


def install(version):
    """Move the clone to a downloaded release. If that one cannot start, go back."""
    _check_clone()
    before = _git("rev-parse", "HEAD").stdout.strip()
    _git("merge", "--quiet", "--ff-only", f"{_tag(version)}^{{commit}}")
    try:
        trial = subprocess.run(
            [sys.executable, "-c", "import lapis_launcher.__main__ as m; print(m.__version__)"],
            cwd=ROOT, capture_output=True, text=True, timeout=60)
        if trial.returncode or trial.stdout.strip() != version:
            raise RuntimeError(f"{version} does not start: {trial.stderr.strip() or trial.stdout.strip()}")
    except (RuntimeError, OSError, subprocess.SubprocessError):
        _git("reset", "--quiet", "--keep", before)
        raise


def restart():
    """Replace this process with the version on disk. Its window closes on the way."""
    print("restarting", flush=True)
    os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def _uptime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)  # unlike monotonic, it counts sleep


class Updater:
    """Works in a background thread and publishes each step as a new `state`."""

    def __init__(self, current=__version__, clock=_uptime):
        self.current, self._clock = current, clock
        self.state = State()
        self.checked = None  # wall time of the last check that got an answer
        self._due = 0.0
        self._last_error = ""

    @property
    def busy(self):
        return self.state.status in ("checking", "installing", "installed")

    def tick(self):
        """Check if it is time to: at the start, then once a day."""
        if not self.busy and self._clock() >= self._due:
            self.check()

    def check(self):
        if not self.busy:
            self._start("checking", "", self._check)

    def install(self):
        if self.state.status == "ready":
            self._start("installing", self.state.version, self._install)

    def _start(self, status, version, work):
        self.state = State(status, version)
        # A daemon, so that a slow network never delays closing the launcher.
        threading.Thread(target=work, args=(version,), daemon=True).start()

    def _log(self, error):
        if error != self._last_error:  # a device without network would repeat it forever
            print("update:", error, flush=True)
        self._last_error = error

    def _check(self, _):
        version = ""
        try:
            version = latest()
            self.checked = time.time()
            if version and parse(version) > parse(self.current):
                download(version)
                result = State("ready", version)
            else:
                result = State("current")
            self._last_error = ""
        except Blocked as e:
            self._log(f"{version} not installed: {e}")
            result = State("blocked", version)
        except _ERRORS as e:
            self._log(str(e))
            result = State("failed")
        self._due = self._clock() + (RETRY if result.status == "failed" else EVERY)
        self.state = result

    def _install(self, version):
        try:
            install(version)
        except (Blocked, *_ERRORS) as e:
            self._log(str(e))
            self.state = State("install_failed", version)
        else:
            self.state = State("installed", version)

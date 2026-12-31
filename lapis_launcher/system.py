"""What is running, and how to open, reach and close it."""

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import icons

SELF_UNIT = "lapis-launcher.service"
# User services the device needs: closing them would cut audio or kill terminal sessions.
_PROTECTED = re.compile(r"(dbus|dbus-broker|pipewire|pipewire-pulse|wireplumber|filter-chain|"
                        r"lapis-terminal|lapis-terminal-save|lapis-launcher|systemd-.*)\.service")


@dataclass(frozen=True)
class Win:
    path: str
    pid: int
    title: str
    icon: str
    unit: str


@dataclass(frozen=True)
class Item:
    """One entry of the grid."""
    key: str
    name: str
    icon: tuple
    state: str  # running, starting, stopped, failed
    unit: str = ""
    win: Win = None
    app: object = None  # None for a window without a manifest


@dataclass(frozen=True)
class Service:
    unit: str
    description: str
    closable: bool


def _systemctl(*args, user=True):
    command = ["systemctl", *(["--user"] if user else []), *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=10)


def _units(user):
    result = _systemctl("list-units", "--type=service", "--all", "--output=json", user=user)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "systemctl failed")
    return json.loads(result.stdout)


def unit_of(pid):
    """The user service a process belongs to, or ''."""
    try:
        group = Path(f"/proc/{pid}/cgroup").read_text()
    except OSError:
        return ""
    found = re.search(r"/user@\d+\.service/(?:.*/)?([^/\n]+\.service)", group)
    return found[1] if found else ""


def read_windows(call):
    """`call` invokes a method of the window manager."""
    windows = [Win(path, pid, title, icon, unit_of(pid))
               for path, _, pid, title, icon in call("ListWindows")[0] if pid != os.getpid()]
    return [w for w in windows if w.unit != SELF_UNIT]  # seen when taking a --snapshot


def _state(unit):
    if unit is None:
        return "stopped"
    return {"active": "running", "reloading": "running", "activating": "starting",
            "failed": "failed"}.get(unit["active"], "stopped")


def build_items(apps, units, windows):
    """Registered apps first, then windows that no manifest claims."""
    by_name = {unit["unit"]: unit for unit in units}
    items, claimed = [], set()
    for app in apps:
        win = next((w for w in windows if w.unit == app.unit), None)
        if win:
            claimed.add(win.path)
        items.append(Item(app.id, app.name, app.icon, _state(by_name.get(app.unit)),
                          app.unit, win, app))
    for win in windows:
        if win.path not in claimed:
            try:
                icon = icons.load(win.icon)
            except (OSError, ValueError):
                icon = icons.load(icons.FALLBACK)
            items.append(Item(win.path, win.title, tuple(icon), "running", "", win))
    return items


def build_services(user_units, system_units):
    def running(units, closable):
        return [Service(u["unit"], u["description"], closable and not _PROTECTED.fullmatch(u["unit"]))
                for u in units if u["sub"] == "running"]
    # What the user can close comes first.
    return sorted(running(user_units, True), key=lambda s: not s.closable) \
        + running(system_units, False)


def read_units():
    return _units(True), _units(False)


def _main_pid(unit):
    if not unit or _PROTECTED.fullmatch(unit):
        return 0
    return int(_systemctl("show", "-P", "MainPID", unit).stdout.strip() or 0)


def _catches_usr1(pid):
    """Without a handler, SIGUSR1 would kill the process."""
    try:
        mask = re.search(r"^SigCgt:\s*(\w+)", Path(f"/proc/{pid}/status").read_text(), re.M)
    except OSError:
        return False
    return bool(mask and int(mask[1], 16) >> (signal.SIGUSR1 - 1) & 1)


def _ok(result):
    if result.returncode:
        print("systemctl:", result.stderr.strip(), flush=True)
    return result.returncode == 0


def open_item(item):
    """Open the app or bring it to the front. Returns opened, no_window, unreachable, failed."""
    app, unit = item.app, item.unit
    if item.state in ("running", "starting"):
        if not item.win:
            return "no_window"
        if app and app.raises and _catches_usr1(item.win.pid):
            os.kill(item.win.pid, signal.SIGUSR1)
            return "opened"
        if not app:
            unit = item.win.unit
            # In a shared unit, such as a terminal, a restart would hit other programs.
            if _main_pid(unit) != item.win.pid:
                return "unreachable"
        return "opened" if _ok(_systemctl("restart", "--no-block", unit)) else "failed"
    if app and app.command:
        _systemctl("reset-failed", unit)  # a failed transient unit keeps its name taken
        result = subprocess.run(
            ["systemd-run", "--user", "--quiet", "--no-block", f"--unit={unit}",
             f"--description={app.name}", f"--working-directory={app.cwd}", "--", *app.command],
            capture_output=True, text=True, timeout=10)
        return "opened" if _ok(result) else "failed"
    return "opened" if _ok(_systemctl("start", "--no-block", unit)) else "failed"


def close_item(item):
    if item.app:
        return _ok(_systemctl("stop", "--no-block", item.unit))
    if _main_pid(item.win.unit) == item.win.pid:
        return close_service(item.win.unit)
    try:
        os.kill(item.win.pid, signal.SIGTERM)
    except OSError as e:
        print("close:", e, flush=True)
        return False
    return True


def close_service(unit):
    if _PROTECTED.fullmatch(unit):
        return False
    return _ok(_systemctl("stop", "--no-block", unit))

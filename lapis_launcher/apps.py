"""App manifests: one TOML file per app in ~/.config/lapis-launcher/apps."""

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import icons

APPS_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lapis-launcher/apps"
_KEYS = {"name", "icon", "unit", "command", "cwd", "raise", "order"}


@dataclass(frozen=True)
class App:
    id: str
    name: str
    icon: tuple
    unit: str
    command: tuple = ()
    cwd: str = ""
    raises: bool = False  # comes to the front on SIGUSR1
    order: int = 100


def parse(path):
    data = tomllib.loads(path.read_text())
    if unknown := set(data) - _KEYS:
        raise ValueError(f"unknown keys: {', '.join(sorted(unknown))}")
    for key, value in data.items():
        kind = {"command": list, "order": int}.get(key, str)
        if not isinstance(value, kind) or not value and key != "order":
            raise ValueError(f"{key} must be a non-empty {kind.__name__}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", path.stem):
        raise ValueError("the file name may only have letters, digits, - and _")
    if "name" not in data:
        raise ValueError("name is missing")
    if ("unit" in data) == ("command" in data):
        raise ValueError("set either unit or command")
    if data.get("raise", "restart") not in ("restart", "signal"):
        raise ValueError('raise must be "restart" or "signal"')
    command = data.get("command", [])
    if not all(isinstance(part, str) for part in command):
        raise ValueError("command must be a list of strings")
    unit = data.get("unit", f"launcher-app-{path.stem}.service")
    if not re.fullmatch(r"[A-Za-z0-9:_.@\\][A-Za-z0-9:_.@\\-]*\.service", unit):
        raise ValueError("unit must be a .service name")
    # A linked manifest finds its icon next to the original file.
    icon = icons.load(data.get("icon", icons.FALLBACK), path.resolve().parent)
    return App(path.stem, data["name"], tuple(icon), unit, tuple(command),
               os.path.expanduser(data.get("cwd", "~")), data.get("raise") == "signal",
               data.get("order", 100))


_cache = {}


def _parse_cached(path):
    """Parse again only when the manifest, or a file next to it such as its icon, changes."""
    folder = path.resolve().parent
    stamp = (path.resolve(), path.stat().st_mtime_ns,
             tuple(sorted((f.name, f.stat().st_mtime_ns) for f in folder.iterdir()
                          if f.suffix in (".png", ".txt"))))
    if path not in _cache or _cache[path][0] != stamp:
        _cache[path] = stamp, parse(path)
    return _cache[path][1]


def load_all(directory=APPS_DIR):
    """Return (apps, errors). A broken manifest never hides the others."""
    apps, errors = [], []
    for path in sorted(directory.glob("*.toml")):
        try:
            apps.append(_parse_cached(path))
        except (OSError, ValueError, RuntimeError) as e:
            errors.append(f"{path.name}: {e}")
    return sorted(apps, key=lambda a: (a.order, a.name.lower())), errors

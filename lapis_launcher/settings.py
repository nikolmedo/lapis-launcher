"""The user's choices, in ~/.config/lapis-launcher/settings.json."""

import json

from . import ui
from .apps import APPS_DIR

PATH = APPS_DIR.parent / "settings.json"


class Settings:
    """Without a `path`, nothing is read or written."""

    def __init__(self, path=None):
        self._path = path
        self.theme = next(iter(ui.THEMES))
        try:
            saved = json.loads(path.read_text()) if path else {}
            if saved.get("theme") in ui.THEMES:
                self.theme = saved["theme"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError) as e:
            print("settings:", e, flush=True)

    def next_theme(self):
        names = list(ui.THEMES)
        self.theme = names[(names.index(self.theme) + 1) % len(names)]
        self._save()

    def _save(self):
        if not self._path:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            draft = self._path.with_suffix(".tmp")
            draft.write_text(json.dumps({"theme": self.theme}) + "\n")
            draft.replace(self._path)  # a power cut never leaves half a file
        except OSError as e:
            print("settings:", e, flush=True)

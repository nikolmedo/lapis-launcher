"""Off the device, such as in CI, blank pictures stand in for the system's icons."""

import atexit
import struct
import tempfile
from pathlib import Path

from lapis_launcher import icons

if not icons.SYSTEM_DIR.exists():
    _folder = tempfile.TemporaryDirectory()
    atexit.register(_folder.cleanup)
    icons.SYSTEM_DIR = Path(_folder.name)
    for _name in ("code", "emptyFrame", "list", "monitor", "settings"):
        (icons.SYSTEM_DIR / f"{_name}.mono").write_bytes(
            struct.pack("<4sHHHH", b"MONO", 16, 16, 2, 0) + b"\x0f\xf0" * 16)

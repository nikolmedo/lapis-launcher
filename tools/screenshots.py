"""Render the README images from made-up data: python3 -m tools.screenshots"""

import struct
import time
import zlib
from pathlib import Path

from lapis_launcher import apps, icons, system, updates
from lapis_launcher.__main__ import Launcher
from lapis_launcher.draw import HEIGHT, WIDTH, Canvas, Font, write_png

DOCS = Path(__file__).resolve().parent.parent / "docs"
STEP = 0.05  # seconds per frame of the animation
HELLO_ICON = "../examples/hello/icon.txt"
SAMPLE = [("Claude Monitor", "monitor", "running"), ("Hello", HELLO_ICON, "running"),
          ("Music", "music", "running"), ("Weather", "sun", "stopped"),
          ("Notes", "todoList", "stopped"), ("Mail", "mail", "failed"),
          ("Games", "gamepad", "stopped")]
SERVICES = [("music-player", "Plays the music library", True),
            ("notes-sync", "Keeps notes up to date", True),
            ("pipewire", "PipeWire Multimedia Service", False),
            ("wireplumber", "Multimedia Service Session Manager", False),
            ("bluetooth", "Bluetooth service", False),
            ("dbus", "D-Bus System Message Bus", False),
            ("NetworkManager", "Network Manager", False),
            ("ssh", "OpenBSD Secure Shell server", False),
            ("systemd-logind", "User Login Management", False)]


def items():
    result = []
    for name, icon, state in SAMPLE:
        picture = tuple(icons.load(icon, DOCS))
        app = apps.App(name, name, picture, "x.service", raises=True)
        win = system.Win("/w", 1, name, "code", "x.service") if state == "running" else None
        result.append(system.Item(name, name, picture, state, "x.service", win, app))
    return result


def hello(count):
    c = Canvas()
    c.text(40, 110, f"Hello. A: {count}", Font("LiberationSans-Bold.ttf", 28))
    return c


def write_apng(path, frames):
    """Write (wire, milliseconds) frames as an animated 1-bit PNG."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 1, 0, 0, 0, 0))
    out += chunk(b"acTL", struct.pack(">II", len(frames), 0))
    sequence = 0
    for index, (wire, delay) in enumerate(frames):
        out += chunk(b"fcTL", struct.pack(">IIIIIHHBB", sequence, WIDTH, HEIGHT, 0, 0, delay, 1000, 0, 0))
        sequence += 1
        lines = b"".join(b"\x00" + wire[y * 50:(y + 1) * 50] for y in range(HEIGHT))
        data = zlib.compress(lines, 9)
        if index:
            out += chunk(b"fdAT", struct.pack(">I", sequence) + data)
            sequence += 1
        else:
            out += chunk(b"IDAT", data)
    path.write_bytes(out + chunk(b"IEND", b""))


class Demo:
    """Runs the real launcher against a made-up clock and system."""

    def __init__(self):
        self.now = 100.0
        self.launcher = Launcher(None, clock=lambda: self.now)
        self.launcher.show(items(), [system.Service(f"{name}.service", text, closable)
                                     for name, text, closable in SERVICES])
        self.launcher.updates = updates.Updater("1.0.0")
        self.launcher.updates.tick = lambda: None  # never the network
        self.frames = []

    def add(self, wire, milliseconds):
        if self.frames and self.frames[-1][0] == wire:
            milliseconds += self.frames.pop()[1]
        self.frames.append((wire, milliseconds))

    def play(self, name, seconds):
        if name:
            self.launcher.handle(name)
        for _ in range(round(seconds / STEP)):
            self.now += STEP
            self.add(self.launcher.frame(), round(STEP * 1000))

    def save(self, name):
        write_png(DOCS / f"{name}.png", self.launcher.frame(), scale=2)


def main():
    system.open_item = lambda item: "opened"
    demo = Demo()
    demo.launcher.arrive()
    demo.play(None, 1.4)
    demo.save("cards")
    demo.play("right", 0.9)
    demo.play("a", 0.9)
    for count, pause in ((0, 700), (1, 350), (2, 800)):
        demo.add(hello(count).to_wire(dark=True), pause)
    demo.launcher.arrive()
    demo.play(None, 0.9)
    demo.play("right", 0.8)
    demo.play("button", 1.2)
    demo.save("confirm")
    demo.play("b", 0.5)
    demo.play("down", 0.8)
    demo.save("services")
    for _ in range(3):
        demo.play("down", 0.3)
    demo.play("b", 0.6)
    demo.play("left", 0.25)
    demo.play("left", 0.8)
    write_apng(DOCS / "demo.png", demo.frames)
    demo.play("up", 0.8)
    for theme in ("grid", "list"):
        demo.play("a", 0.1)
        demo.launcher.selected = 0
        demo.launcher._settle()
        demo.play("b", 0.8)
        demo.save(theme)
        demo.launcher.selected = len(demo.launcher.items) + 1  # the Settings card
        demo.play("a", 0.8)
    demo.play("a", 0.1)
    demo.play("down", 0.5)
    demo.launcher.updates.checked = time.mktime((2026, 1, 1, 12, 0, 0, 0, 0, -1))
    demo.launcher.updates.state = updates.State("ready", "1.1.0")
    demo.launcher.poll_updates(visible=False)
    demo.play(None, 0.1)
    demo.save("settings")
    demo.play("a", 0.8)
    demo.save("update")


if __name__ == "__main__":
    main()

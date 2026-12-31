"""Client for the lapis-hwserviced app-window protocol, version 1.

Reference: /usr/share/lapis-hwserviced/app-window/{protocol.json,sdk-rust/README.md}

The system has no call to bring a window to the front, but it always shows a
newly created one. `raise_()` uses that: it replaces the window with a new one,
so the process keeps its state. SIGUSR1 triggers it, which is how the launcher
switches to an app that is already running.
"""

import select
import signal
import socket
import struct
import time

from gi.repository import Gio, GLib

SERVICE = "ai.pamir.Lapis1"
PATH = "/ai/pamir/Lapis1/AppWindowManager"
IFACE = "ai.pamir.Lapis1.AppWindowManager"
HOME = "/ai/pamir/Lapis1/AppWindows/Home"

_HEADER = struct.Struct("<4sHHHHIIIQQQII")
_FRAME_BYTES = 12000
_RETRY = 1.0  # the system accepts one new window per process per second
_RELEASE = 0.06  # and needs a moment to let go of the old one; a failed try counts too

_CLIENT_FRAME, _VISIBILITY, _REQUESTED, _PRESENTED, _DROPPED, _CLOSING, _BACK, _INPUT = range(1, 9)
_INPUT_NAMES = {1: "a", 3: "button", 5: "up", 6: "down", 7: "left", 8: "right"}
_USER_CLOSED = 6


class Window:
    """One app window. Call `wait()` in a loop and `submit()` when `ready`."""

    def __init__(self, title, icon):
        self._title, self._icon = title, icon
        self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self._wake, wake_write = socket.socketpair()
        self._wake.setblocking(False)
        wake_write.setblocking(False)
        self._wake_write = wake_write
        self._raise_asked = False
        signal.signal(signal.SIGUSR1, self._on_signal)
        signal.set_wakeup_fd(wake_write.fileno())
        self._sock = None
        self._retry_at = 0.0
        self._last_error = ""
        self._reset()

    def _on_signal(self, *_):
        self._raise_asked = True

    def _reset(self):
        self.path = None
        self.visible = False
        self._ids, self._token, self._sequence, self._requested = None, 0, 1, False

    def call(self, method, args=None, fds=None):
        return self._bus.call_with_unix_fd_list_sync(
            SERVICE, PATH, IFACE, method, args, None,
            Gio.DBusCallFlags.NONE, 5000, fds, None)[0].unpack()

    @property
    def ready(self):
        return self.visible and self._requested

    def raise_(self):
        """Come to the front."""
        self._drop()
        time.sleep(_RELEASE)
        self._open()

    def _drop(self):
        if self._sock:
            self._sock.close()
            self._sock = None
        self._reset()

    def _open(self):
        """Create the window, or leave it for a later `wait()` if the system refuses."""
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        ours.setblocking(False)
        theirs.setblocking(False)
        fds = Gio.UnixFDList.new()
        handle = fds.append(theirs.fileno())  # duplicates the descriptor
        theirs.close()
        self._retry_at = time.monotonic() + _RETRY
        try:
            self.path = self.call(
                "CreateWindow", GLib.Variant("(ssh)", (self._title, self._icon, handle)), fds)[0]
        except GLib.Error as e:
            # Expected while the device boots, sleeps, or has not released the old window.
            ours.close()
            if e.message != self._last_error:
                print("window:", e.message, flush=True)
            self._last_error = e.message
            return
        self._last_error = ""
        self._sock = ours

    def wait(self, timeout):
        """Wait up to `timeout` seconds and return the inputs received.

        Inputs: a, b, button, up, down, left, right. Exits the process when the
        user closes the window from the system switcher.
        """
        if self._sock is None:
            pause = self._retry_at - time.monotonic()
            if pause > 0:
                time.sleep(min(pause, timeout))
            if time.monotonic() >= self._retry_at:
                self._open()
            return []
        ready = select.select([self._sock, self._wake], [], [], timeout)[0]
        if self._wake in ready:
            self._wake.recv(4096)
        if self._raise_asked:
            self._raise_asked = False
            self.raise_()
            return []
        return self._read() if self._sock in ready else []

    def _read(self):
        inputs = []
        while True:
            try:
                packet = self._sock.recv(65536)
            except BlockingIOError:
                return inputs
            except OSError:
                packet = b""
            if not packet:
                self._drop()  # lapis-hwserviced went away; wait() opens a new window
                return inputs
            (magic, version, kind, _, flags, win, win_gen, vis_gen, _, token, _, _, _) = \
                _HEADER.unpack_from(packet)
            if magic != b"LPFW" or version != 1:
                raise RuntimeError("unknown packet from lapis-hwserviced")
            if kind == _VISIBILITY:
                self.visible = bool(flags & 1)
                self._ids, self._token = (win, win_gen, vis_gen), token
                self._requested, self._sequence = False, 1
            elif kind == _REQUESTED:
                self._requested = True
            elif kind == _BACK:
                inputs.append("b")
            elif kind == _INPUT and (flags & 0xFF) in _INPUT_NAMES:
                inputs.append(_INPUT_NAMES[flags & 0xFF])
            elif kind == _CLOSING:
                if flags == _USER_CLOSED:
                    raise SystemExit(0)
                self._drop()
                return inputs

    def submit(self, wire, handles_back=False):
        """Send one frame. Only valid while `ready`.

        With `handles_back`, B reaches the app; otherwise it opens the system switcher.
        """
        assert self.ready and len(wire) == _FRAME_BYTES
        # Bits: full frame, reports B, leaves B to the system, takes the other inputs.
        flags = 1 | 2 | (0 if handles_back else 4) | 8
        header = _HEADER.pack(b"LPFW", 1, _CLIENT_FRAME, _HEADER.size, flags, *self._ids,
                              self._sequence, self._token, 0, _FRAME_BYTES, 0)
        try:
            self._sock.send(header + wire, socket.MSG_NOSIGNAL)
        except BlockingIOError:
            return False
        except OSError:
            self._drop()
            return False
        self._requested = False
        self._sequence += 1
        return True

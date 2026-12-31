---
name: lapis-app
description: Add an app to the launcher on the PamirAI Lapis One's built-in 400x240 screen, or build a new app for that screen. Use when the user wants an app, script or service to appear in the Lapis launcher, to have an icon there, to open or switch to it from the device, to draw on the device's screen, or when a launcher entry is missing, fails to open, or restarts on every switch.
---

# Add an app to the Lapis launcher

An app appears in the launcher when a TOML manifest for it exists in
`~/.config/lapis-launcher/apps/`. The launcher rereads that folder every few
seconds, so it never needs a restart.

These steps expect the launcher in `~/git/LapisLauncher`. If it is elsewhere, find it with
`systemctl --user show -P WorkingDirectory lapis-launcher`.

## 1. Choose the case

| The user has | Do |
|---|---|
| A systemd user service | Manifest with `unit` (step 3) |
| A program that already opens a Lapis window | Manifest with `command` (step 3) |
| A server or script with no screen | Manifest with `command`. It can be opened and closed, but A shows `Running, no screen` |
| An idea for a new app | Write it first (step 2) |

## 2. Write an app with a screen

Use Python with the standard library and `gi`. The device has no pip, compiler,
Pillow or pycairo. Copy the two helper files; they do not depend on each other or
on the launcher:

```sh
mkdir -p ~/git/MyApp && cd ~/git/MyApp
cp ~/git/LapisLauncher/lapis_launcher/{window,draw}.py .
```

Start `app.py` from this template:

```python
import sys

from draw import Canvas, Font, write_png
from window import Window

title = Font("LiberationSans-Bold.ttf", 28)
body = Font("LiberationSans-Regular.ttf", 14)


def draw(count):
    c = Canvas()
    c.text(20, 50, "My app", title)
    c.text(20, 90, f"A pressed {count} times", body)
    return c.to_wire(dark=True)


def main():
    if sys.argv[1:2] == ["--snapshot"]:
        write_png(sys.argv[2], draw(3), scale=2)
        return
    window = Window("My app", "code")
    count, shown = 0, None
    while True:
        inputs = window.wait(0.5)
        count += inputs.count("a")
        if not window.visible:
            shown = None
            continue
        frame = draw(count)
        if window.ready and (inputs or frame != shown) and window.submit(frame):
            shown = frame


main()
```

Rules the loop must keep:

- Submit only while `window.ready`, and answer every input with a frame. The system
  stops sending inputs after four without one.
- Do slow work in a thread. A blocked loop looks frozen.
- Draw between x 4-395 and y 4-214. The system toolbar covers the rest.
- Do nothing costly while `window.visible` is false.
- One window per process. Its title is 1 to 30 printable ASCII characters and its icon a
  system icon name.

| Call | Meaning |
|---|---|
| `window.wait(seconds)` | Inputs received: `a`, `b`, `button` (fingerprint), `up`, `down`, `left`, `right` |
| `window.submit(frame, handles_back=False)` | Send a frame. With `True`, B reaches the app; otherwise it opens the system app switcher |
| `c.text(x, baseline, text, font, ink=True, right=False)` | Text; `right=True` aligns to `x` on the right |
| `c.rect(x, y, w, h, ink=True)`, `c.frame(x, y, w, h)` | Filled box, outline. `ink=False` erases |
| `c.bitmap(x, y, rows, ink=True)` | Picture from strings of `#` and `.` |
| `font.width(text)`, `font.fit(text, width)` | Measure, shorten with an ellipsis |

A click of the fingerprint button can also arrive as a swipe. If the app uses both,
ignore swipes for 0.4 s after `button`.

Render it with `python3 app.py --snapshot frame.png` and look at the image before
going on. Fonts are in `/usr/share/fonts/truetype/liberation/`.

## 3. Write the manifest

Keep it in the app's repository. Its file name, without `.toml`, is the app's id:
letters, digits, `-` and `_` only.

```toml
name = "My app"
icon = "code"
command = ["/usr/bin/python3", "-u", "app.py"]
cwd = "~/git/MyApp"
raise = "signal"
```

| Key | Meaning |
|---|---|
| `name` | Required. Shown under the card; about 30 characters fit |
| `command` | Program and arguments. No shell and no `~`: use absolute paths, or paths relative to `cwd` |
| `cwd` | Working directory for `command`. Defaults to the home folder; `~` works here |
| `unit` | An existing user service such as `"my-app.service"`, instead of `command` |
| `icon` | System icon name, or a `.png` or `.txt` file relative to the manifest |
| `raise` | `"signal"` or `"restart"` (default). See below |
| `order` | Lower comes first. Defaults to 100 |

**Icon.** System names are listed in `/usr/share/lapis-hwserviced/app-window/icon-catalog.json`.
Custom icons are scaled to 96x96 in one color, and smaller ones are smoothed: 16x16 pixel
art works well, and 96x96 keeps every detail. Leave a small margin. In a
`.txt`, `#` is ink. In an RGB or RGBA `.png`, dark opaque pixels are ink.

**Raise.** The system cannot bring another program's window to the front, but it always
shows a new one. With `"restart"`, going to a running app restarts it and loses its
unsaved state. Use `"signal"` when the app opens a new window on SIGUSR1; the `Window`
helper from step 2 does. Never declare it for an app that does not.

## 4. Install and verify

```sh
mkdir -p ~/.config/lapis-launcher/apps
ln -s ~/git/MyApp/my-app.toml ~/.config/lapis-launcher/apps/
cd ~/git/LapisLauncher && python3 -m lapis_launcher --check
```

`--check` must print `ok` for the app. Then start a `command` app exactly as the launcher
would; the unit name must be `launcher-app-<id>`:

```sh
systemd-run --user --unit=launcher-app-my-app --working-directory="$HOME/git/MyApp" \
    -- /usr/bin/python3 -u app.py
systemctl --user is-active launcher-app-my-app
journalctl --user -u launcher-app-my-app -n 20 --no-pager
```

With `raise = "signal"`, check that the process survives the switch. The id printed
before and after must match:

```sh
systemctl --user show -P MainPID launcher-app-my-app
systemctl --user kill -s USR1 launcher-app-my-app; sleep 1.5
systemctl --user show -P MainPID launcher-app-my-app
```

This takes over the device's screen, so tell the user. Finish with
`systemctl --user stop launcher-app-my-app`; the launcher returns by itself. Ask the
user to open the app with A, since only they can press the buttons.

## Problems

| Symptom | Cause |
|---|---|
| Not in the launcher | `--check` reports the mistake; the launcher log has it too |
| `That failed. See the log` | `journalctl --user -u lapis-launcher -n 20` |
| Opens and closes at once | The program ended. Read its own unit's log |
| `Running, no screen` | It has not opened a window, or opened it from a process outside its unit |
| The hint for A says `Restart` | The manifest has no `raise = "signal"` |
| `app-window creation rate exceeded` | More than one window attempt in a second, failed ones included |

To remove an app, close it and delete its link in `~/.config/lapis-launcher/apps/`.

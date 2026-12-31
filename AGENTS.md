# AGENTS.md

Guidance for coding agents working on this repository. See [README.md](README.md) for
what the launcher does. To add an app to it, follow
[skills/lapis-app/SKILL.md](skills/lapis-app/SKILL.md) instead; that needs no change here.

## Commands

```sh
python3 -m unittest discover -s tests -t .         # run all tests
python3 -m unittest tests.test_launcher.Watching   # run one group
python3 -m lapis_launcher --check                  # validate the installed manifests
python3 -m lapis_launcher --snapshot /tmp/f.png    # render the real cards to a PNG
python3 -m tools.screenshots                       # redraw the images in docs/
systemctl --user restart lapis-launcher            # apply code changes
systemctl --user kill -s USR1 lapis-launcher       # bring the launcher to the front
journalctl --user -u lapis-launcher -n 30          # read the log
```

There is no build step, linter or package to install.

## Layout

| File | Responsibility |
|---|---|
| `lapis_launcher/__main__.py` | Arguments, main loop, state, input and motion (`Launcher`), when to return to the front (`Watcher`) |
| `lapis_launcher/apps.py` | Reads and validates manifests |
| `lapis_launcher/system.py` | Services and windows: list, open, switch, close |
| `lapis_launcher/updates.py` | Finds, downloads and installs releases (`Updater`) |
| `lapis_launcher/settings.py` | The user's saved choices (`Settings`) |
| `lapis_launcher/ui.py` | Screen layout and all on-screen text |
| `lapis_launcher/fx.py` | Easing (`Tween`), dithered shapes, slides, scaled icons |
| `lapis_launcher/icons.py` | Loads and smooths system, PNG and text icons |
| `lapis_launcher/window.py` | `lapis-hwserviced` app-window protocol client |
| `lapis_launcher/draw.py` | 1-bit canvas, FreeType text, PNG output |
| `apps/`, `examples/` | Manifests kept here; a complete sample app |
| `skills/lapis-app/` | App guide, also a Claude Code skill |
| `.github/workflows/` | Tests on every push; a release for every version tag |
| `tools/screenshots.py` | Plays the real launcher with made-up data and saves the README images |

`Launcher.refresh()` reads manifests, units and windows in a background thread and `show()`
takes the result. `handle()` changes the state at once and starts tweens; `frame()` draws
wherever they are now, and `Window.submit()` sends it. `ui.py` gets positions as fractions
and knows nothing about time.

## Rules

- **English only**, on-screen text included.
- **No new dependencies.** Use the standard library, `gi.repository.Gio`/`GLib`, and
  system libraries through `ctypes`.
- **`window.py` and `draw.py` stay standalone.** Apps copy them, so they must not import
  from this package. Changing their public methods means updating the skill's template.
- **The skill is the manifest reference.** Update it when a key, message or limit changes.
- **No private data in the repository.** Screenshots come from `tools/screenshots.py`,
  never from a real device.

## Behavior to preserve

- Closing always asks first. System services and the units in `_PROTECTED` can never be
  closed: `lapis-terminal` holds the user's terminal sessions.
- SIGUSR1 goes only to apps that declare `raise = "signal"` and have a handler. It kills
  any other process.
- A window without a manifest may live in a shared unit, such as a terminal. Restart or
  stop the unit only if the window belongs to its main process.
- A broken manifest is logged and skipped. It never hides the other apps.
- The launcher returns when the app on display ends, but not when the user chose Home.

- An update is installed only after the user accepts, and never over local changes, local
  commits or another branch. A release that does not start is undone.
- `Launcher` without `settings` keeps them in memory, so tests and screenshots never touch the
  user's file.
- Every theme in `ui.THEMES` reaches all apps, Services and Settings, and has a `spot()` for the
  opening animation to grow from.
- `Updater` works in its own thread and only publishes `state`. A hidden launcher keeps
  checking but asks once it is back on display.

## Releasing

With `main` pushed and its tests green: `git tag vX.Y.Z && git push origin vX.Y.Z`

The tag is the version; no file holds it. A launcher reads the newest `vX.Y.Z` tag in its own
history (`updates.installed()`). The workflow runs the tests, checks that the tag is the newest
version and is on `main`, and publishes the release. A release created on GitHub's website works
too, but is public before those checks end. Every launcher will offer it, so never move a published tag or rewrite
`main`. Keep `__version__` readable in `lapis_launcher/__main__.py`: the installed version checks
it there before accepting a new one. Updates do not touch the user's copy of `lapis-launcher.service`.

Off the device, `tests/__init__.py` provides blank system icons. Add there any new icon name
that the tests load.

## Pitfalls

**Coming to the front.** The system has no call for it. A new window is always shown, so
`raise_()` replaces the window. Three limits shape it: one window per process, a short
delay before the old one is released, and one creation attempt per second, failed ones
included. That is why it sleeps before the first try instead of retrying quickly.

**Display.**
- The frame is 400x240, 1 bit per pixel. Draw nothing below y = 214, where the system
  toolbar sits.
- Send a frame only after the daemon requests one, and answer every input with one.
- The protocol reference is in `/usr/share/lapis-hwserviced/app-window/`.

**Motion and CPU.** A frame takes 4 to 9 ms to draw. Keep it under 25 ms, the display's limit.
Everything animated must end: transitions take under half a second, and the looping details
stop 20 seconds after the last input. Their `PHASES` frames are cached, so clear `_cache`
whenever the content changes. Never read the system on the drawing thread.

**Live tests take over the user's screen.** Say so first, use `examples/hello`, and leave
the user's own apps alone.

## Before finishing a change

1. Run the tests.
2. For visual changes, run `python3 -m tools.screenshots` and look at the images.
3. Restart `lapis-launcher` and check its log.
4. Update `README.md`, the skill and this file if they no longer match.

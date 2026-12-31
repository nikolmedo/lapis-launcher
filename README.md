# Lapis Launcher

**A home screen for your PamirAI Lapis One.** Turn on the device and your apps are
there: open one, jump to another, close what you don't need, all with one thumb.

![Sliding through apps, opening one and browsing services](docs/demo.png)

## Why

The Lapis One can run anything you write, but its system switcher only knows
programs that are already open. To start one you need a terminal. Lapis Launcher puts
that on the device itself:

- **Made to move.** Cards glide, grow and open into your app, drawn for the 1-bit display.
- **Three looks.** Show your apps as cards, a grid or a list.
- **Ready at boot.** It starts with the Lapis and comes back whenever an app ends.
- **Your apps, with name and icon.** Use the system's icons, a PNG, or pixel art in a
  text file.
- **Five lines to add an app.** One small TOML file. No SDK, build or restart.
- **Switch without losing your place.** Apps that support it come back in under half a
  second, exactly as you left them.
- **See everything that runs.** Every user and system service in one list.
- **Hard to break things.** Closing always asks first, and services the device depends
  on are locked.
- **Keeps itself up to date.** It finds new releases and asks before restarting into them.
- **Nothing to install.** Plain Python that runs on the stock device image.

## Screens

| Your apps | Every service | Asks before closing |
|---|---|---|
| ![App cards with icons](docs/cards.png) | ![List of services](docs/services.png) | ![Close confirmation](docs/confirm.png) |

| Grid theme | List theme |
|---|---|
| ![Apps in a grid](docs/grid.png) | ![Apps in a list](docs/list.png) |

| Settings | Asks before updating |
|---|---|
| ![Settings with an update available](docs/settings.png) | ![Update confirmation](docs/update.png) |

The images show sample apps and services, drawn by the real interface.

## Install

You need a Lapis One and a user in the `lapis-display-client` group, which the default
`lapis` user is. Keep the project in `~/git/LapisLauncher`, where the service expects it:

```sh
git clone https://github.com/nikolmedo/lapis-launcher.git ~/git/LapisLauncher
cd ~/git/LapisLauncher
mkdir -p ~/.config/systemd/user
cp lapis-launcher.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now lapis-launcher
```

To start at boot without anyone logging in, the user needs lingering:
`loginctl enable-linger`.

## Themes

Swipe up, or open the Settings card, and press A on **Theme** to change how your apps are shown.
The choice is kept in `~/.config/lapis-launcher/settings.json`.

| Theme | Shows | Swipes |
|---|---|---|
| Cards | One large app at a time | Left and right move, up opens settings, down opens services |
| Grid | Ten apps, with the name of the selected one | All four move |
| List | Five apps, with their names | Up and down move |

In the grid and the list, Services and Settings are at the end. Both wrap around, so in the list
one swipe up from the first app gets there.

## Updates

The launcher looks for a new [release](https://github.com/nikolmedo/lapis-launcher/releases)
when it starts and once a day after that. It downloads it in the background and asks to
restart. Press A to restart into the new version, or B to be asked again the next day.

To check at any time, open Settings and press A on **Software update**.

If you changed the launcher's code or are on another branch, it never touches your work: Settings
shows `use git pull` instead. A version that cannot start is undone.

Version 1.0.0 is the first one that can update itself. From an older copy, run `git pull` and
`systemctl --user restart lapis-launcher` once.

## Add your app

Create `~/.config/lapis-launcher/apps/my-app.toml`:

```toml
name = "My app"
icon = "globe"
command = ["/usr/bin/python3", "app.py"]
cwd = "~/git/MyApp"
```

It appears within seconds. Already have a systemd user service? Replace `command` and
`cwd` with `unit = "my-app.service"`.

The [app guide](skills/lapis-app/SKILL.md) covers every option, custom icons, instant
switching, and a template for a new app with its own screen.

### Let Claude do it

That guide is also a Claude Code skill. Install it once:

```sh
mkdir -p ~/.claude/skills
ln -s ~/git/LapisLauncher/skills/lapis-app ~/.claude/skills/
```

Then ask for what you want: *"Make a pomodoro timer for my Lapis and add it to the
launcher."*

### Try the example

```sh
mkdir -p ~/.config/lapis-launcher/apps
ln -s ~/git/LapisLauncher/examples/hello/hello.toml ~/.config/lapis-launcher/apps/
```

## Controls

| Input | Apps (Cards theme) | Services | Settings |
|---|---|---|---|
| Swipe left or right | Previous or next app | Left: back | Left: back |
| Swipe up or down | Up: settings. Down: all services | Move | Move |
| A | Open the app, or go to it | | Change the selected setting |
| Fingerprint button | Close | Close | |
| B | System app switcher | Back | Back |

Moving bars mark a running app. With five or more cards the row is endless. The other
[themes](#themes) move differently. To return from an app, press B and pick the launcher. If
the app uses B itself, press it twice.

## Good to know

- **Some apps restart when you switch to them.** The hint then says `Restart` instead of `Go`. The
  system cannot bring another program's window forward, so an app has to
  [support it](skills/lapis-app/SKILL.md#3-write-the-manifest).
- **The launcher does not stay closed.** It returns 2 seconds after you close it from the
  switcher. To stop it: `systemctl --user stop lapis-launcher`.
- **It claims the screen after a boot.** For the first minute it goes back on top, once
  per app, when others open by themselves. Your first button press ends that.
- **The bars rest after 20 seconds** without input, to save power.
- **Closing lasts until the next boot** if the app's service is enabled.

## Troubleshooting

```sh
python3 -m lapis_launcher --check         # find mistakes in the manifests
journalctl --user -u lapis-launcher -f    # follow the log
```

## Contributing

[AGENTS.md](AGENTS.md) explains the architecture and the project's rules, for people and
coding agents alike.

## License

[MIT](LICENSE)

---

This is a community project. It is not affiliated with or endorsed by PamirAI.

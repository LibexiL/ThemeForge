<p align="center"><img src="docs/icon.png" width="96" alt="WetPaint icon"></p>
<h1 align="center">WetPaint</h1>
<p align="center">One palette for your whole desktop.</p>

> **WetPaint used to be called ThemeForge.** It's the same app: installed copies update as usual and keep their settings. The repo and the download files still use the old name for now, so older versions can find the update.

Pick a theme, pull one from your wallpaper or let it follow the album art of whatever's playing. WetPaint then recolors your terminal, your desktop, your apps and your desktop panels and music visualizers to match.

Built for **Nobara Linux** and any Fedora-based KDE Plasma 6 setup, and also available for **Windows 10 and 11** ([see below](#windows)).

![Colors tab](docs/screenshots/colors.png)

## Features

### Colors
- 8 built-in themes, plus 8 more community themes you can browse and install from inside the app.
- Generate a dark or light palette from any wallpaper.
- Edit the interface colors, all 16 terminal colors, and a cava gradient of up to 8 stops.
- A live preview shows a KDE window and a terminal running cava.
- Save, import and export your own themes, and share them with everyone through a pull request (see [CONTRIBUTING.md](CONTRIBUTING.md)).

### One click themes all of this

| Target | What happens |
|---|---|
| kitty | Writes `themeforge.conf`, includes it last in `kitty.conf`, and live-reloads open windows. |
| cava | Rewrites only the `[color]` section of its config and live-reloads. |
| KDE Plasma | Applies a color scheme and accent color to apps, panels and title bars. GTK apps using Breeze follow it. |
| Konsole / Yakuake | Sets a color scheme on your default profile. |
| Icons | Switches your icon theme and recolors Papirus folders to match your accent. |
| Discord | Writes a theme for Vencord, Vesktop, Equicord or BetterDiscord. Turn it on once and it updates live. |
| Spotify | Applies a Spicetify color scheme. |
| btop | Writes a btop theme and selects it. |
| Starship | Sets a palette so the named colors in your prompt follow your theme. |
| Vivaldi | Exports a theme for you to import. |
| Widgets, panels & visualizers | Everything WetPaint draws switches colors instantly. |
| Your own conky configs | Opt-in: swaps `color0–9` / `default_color` for palette colors. |
| Wallpaper | Sets the image the palette came from. |

Every file is backed up before WetPaint first touches it. **Restore my original files** puts everything back, including your KDE colors, accent and icon theme.

### Desktop widgets (conky)

![Widgets tab](docs/screenshots/widgets.png)

Build widgets from blocks:
- Clock, date, calendar, headings and text
- CPU, RAM, disk and network, as graphs or bars
- CPU temperature, and GPU usage and temperature (AMD and NVIDIA)
- Top processes and uptime
- Now playing and weather
- Any shell command
- Separators and spacers

While a widget is running, edits show up on it live.

### Panels

![Panels tab](docs/screenshots/panels.png)

Panels are animated, clickable windows on your desktop, drawn by WetPaint in your palette.

| Panel | What it does |
|---|---|
| Games launcher | Every shortcut in a folder as an icon grid. Icons lift and glow on hover and bounce when clicked. |
| Now playing | Album art (square or a spinning record), scrolling titles, a seekable progress bar and playback buttons that pulse with the bass. |
| Clock | Digital with a sweeping seconds ring, plain digital, or analog. |
| System gauges | Animated arc gauges for CPU, RAM, GPU (NVIDIA or AMD), temperatures and disk, plus per-thread CPU bars and network speed. |
| Weather | Animated icons and a 3-day forecast from wttr.in. |
| Calendar | Month view you can page through. Today glows. |
| Countdown | Days, hours, minutes and seconds to any date, with flip-clock digits. |
| Drives | Free space on every drive, detected automatically. |
| Network graph | Live download and upload, scrolling smoothly. |
| Notes & to-do | Shows a Markdown file. Click checkboxes to tick them off in the file itself. |
| Lyrics | Synced lyrics for whatever's playing, from [LRCLIB](https://lrclib.net). The current line fills in word by word, and you can click a line to jump to it. |

Every panel can be customized:
- **Look:** background (solid, gradient, frosted glass, outline), highlight color, font, text size, corner radius, drop shadow.
- **Motion:** entrance (fade, slide, pop), animation speed, breathing glow, animated shimmer outline, glow with the bass, and fade-out while the mouse is over it.

To place a panel, right-click it on the desktop, choose **Move this panel**, and drag it where you want. It snaps into line with your other panels (matching edges or centers, or side by side with an even gap) and with the screen's edges and center, and guide lines show what it lined up with. Hold **Shift** to place it freely.

### Music visualizers

![Visualizers tab](docs/screenshots/visualizers.png)

Run as many as you want at once, each in its own click-through window:
- **10 styles:** bars, mirrored bars, LED blocks, dot columns, wave, mirrored wave, radial ring, a glowing **orb**, a **particle fountain**, and a **frame** that wraps around a panel. A frame around the now playing card turns it into a speaker.
- **Motion:** falling **peak caps**, **spin** for the ring, orb and frame, and **flowing colors** that cycle the gradient.
- **Appearance:** palette gradient or a single color, stereo mode with bass in the middle, rounded bars, bass glow, opacity, smoothing and frame rate.
- **Placement:** any corner or edge, offset in pixels, and choice of monitor.

Audio comes from cava, so anything PipeWire or PulseAudio plays drives them. Each visualizer can listen to everything, a specific output device or an input device. On Windows it can also listen to only certain apps, or everything except certain apps (for example, to keep Discord voice chat out).

### Profiles, album-art mode and the tray icon

![Profiles tab](docs/screenshots/profiles.png)

- **Profiles** save your whole setup: palette, wallpaper, targets, and which widgets, visualizers and panels are running. Switch between "Gaming" and "Chill" in one click, from the tray icon, a keyboard shortcut or the command line.
- **Album-art mode** recolors your desktop (you pick which parts) to match the cover of the song that's playing. It works with any player playerctl can see: Spotify, browsers, mpv, Strawberry, Elisa and so on. It goes back to your own theme when the music stops.
- **Wallpaper Engine** (Windows, or the Wallpaper Engine for KDE plugin on Linux): tick "Match my Wallpaper Engine wallpaper" and every wallpaper you pick recolors your desktop. With several monitors, choose which one to follow. Video and scene wallpapers use their preview image.
- **Tray icon** gives quick access to profiles, themes and album-art mode. Middle-click it to switch to the next profile.

### Auto-updates
WetPaint checks this repo's releases on startup and verifies each download's SHA-256 checksum before replacing anything.

## Install

One-liner (downloads the latest release and verifies its checksum):

```bash
curl -fsSL https://github.com/LibexiL/ThemeForge/releases/latest/download/install.sh | bash
```

Or from a clone:

```bash
git clone https://github.com/LibexiL/ThemeForge.git
cd WetPaint
bash install.sh
```

The installer pulls in `python3-pyside6 cava conky playerctl curl` with dnf. It then installs WetPaint to `~/.local/share/themeforge` and adds it to your app menu. You can also launch it by running `themeforge`.

**As a Fedora/Nobara package**, if the COPR repo is published:

```bash
sudo dnf copr enable libexil/themeforge
sudo dnf install themeforge
```

Packaged installs are updated by `dnf` rather than the built-in updater.

## Windows

Download **ThemeForge-Setup.exe** from the [latest release](https://github.com/LibexiL/ThemeForge/releases/latest) and run it. It installs just for you (no admin prompt) and adds WetPaint to the Start menu. Prefer not to install? **ThemeForge-Windows.zip** is a portable copy: unzip it anywhere and run `ThemeForge.exe`.

Neither needs Python. The installed version updates itself: when a new release is out, click **Update** and WetPaint closes, installs it and opens again, bringing back any panels and visualizers that were running.

> Windows may show a SmartScreen warning the first time, because the installer isn't code-signed. Click **More info → Run anyway**.

### What it themes on Windows

| Target | What happens |
|---|---|
| Windows colors | Sets the accent color, dark or light mode (follow the palette, or always dark or light), and optionally colors title bars, Start and the taskbar. |
| Windows Terminal | Adds a color scheme called ThemeForge and makes it the default for every profile. |
| Panels & visualizers | Everything WetPaint draws switches colors instantly. |
| Wallpaper | Sets the image the palette came from. |
| Discord | Vencord, Vesktop, Equicord or BetterDiscord. |
| Spotify | Spicetify color scheme. |
| Starship | Palette for `starship.toml`. |
| Rainmeter | Writes color variables to `Skins\ThemeForge\@Resources\Colors.inc` that your skins can `@Include`. |
| Vivaldi | Exports a theme for you to import. |

**Restore my original files** puts back your accent color and light/dark mode as well as any file WetPaint changed.

### Window effects, Alt+Tab and the dock

These are Windows-only, and live in the **Effects** tab.

- **Window effects** bring KDE Plasma's animations to Windows: minimized windows pour into the taskbar like a magic lamp (or shrink, glide or fade), come back out of it when restored, and new windows pop in. Pick the effects and speed, and watch a preview, in the Effects tab.
- **Alt+Tab** opens a themed switcher: live previews in a grid, a 3D cover flow, a 3D carousel, a 3D flip stack, or just icons. Hold Alt, press Tab to move along (Shift+Tab to go back), and let go to switch. Arrows and the mouse work too; Esc cancels and Delete closes a window. A quick tap still switches straight to your last window.
- **The dock** is a panel type (Panels → Add → Dock) that works as an animated taskbar: pinned and open apps, icons that pop in and shrink away as apps open and close, magnify or lift under the mouse and bounce while launching. It can auto-hide when the mouse leaves, hide the Windows taskbar while it runs, and has its own theming options (tiles, markers, spacing, hover effects, labels). Right-click an app for End task.

Turn them all off from the Effects tab, or with **Restore my original files**.

### What works differently

- **Panels and visualizers** work as on Linux. They stay visible when you press Win+D and are kept out of the taskbar and Alt+Tab.
- **Visualizers** listen to whatever your speakers or headphones are playing. You don't need cava or anything else.
- **The now playing card and album-art mode** read the Windows media controls (the ones in the volume flyout). That covers Spotify, browsers, the Media Player app and most other players.
- **The games launcher** shows `.lnk`, `.url` and `.exe` files, so Steam and Epic desktop shortcuts work. "Copy game shortcuts from my Desktop" also picks up shortcuts on the shared Public desktop.
- **The keyboard shortcut** for "Next profile" is Ctrl+Alt+Shift+T. You can change it in the shortcut's Properties.
- **Not available on Windows:** the conky widget builder (panels cover the same things), and the KDE, Konsole, kitty, cava, btop and icon-theme targets.
- **GPU usage** is read for any GPU. **GPU temperature** needs an NVIDIA GPU, and CPU temperature isn't shown, because Windows doesn't expose it without extra drivers.

### Running from source on Windows

```powershell
git clone https://github.com/LibexiL/ThemeForge.git
cd WetPaint
py -m pip install -r requirements-windows.txt
pyw themeforge.py
```

To build the installer yourself, install [Inno Setup 6](https://jrsoftware.org/isinfo.php) and run `powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1`.

## Command line

```
themeforge                     open the app (the command keeps its old name)
themeforge --apply             re-apply your saved theme
themeforge --profile Gaming    switch to a profile
themeforge --next-profile      switch to the next profile (bind it to a shortcut)
themeforge --list-profiles
themeforge --update            update to the latest release
themeforge --restore           put back every file WetPaint changed
themeforge --fix-windows       keep WetPaint's desktop windows out of the taskbar
themeforge --fx                run the window effects and Alt+Tab switcher (Windows; normally started for you)
themeforge --start-widgets     start everything marked "start at login"
themeforge --version
themeforge --selftest          check that everything works and print a report (handy for bug reports)
```

On Windows, run these with `ThemeForge.exe` (in `%LOCALAPPDATA%\Programs\ThemeForge`) instead of `themeforge`.

## Uninstall

```bash
bash uninstall.sh            # offers to restore your original configs, keeps saved themes
bash uninstall.sh --purge    # also deletes ~/.config/themeforge
```

## Troubleshooting

On Windows, start with `ThemeForge.exe --selftest report.json` and attach `report.json` to your issue. Logs for each panel and visualizer are in `%APPDATA%\ThemeForge\panels` and `%APPDATA%\ThemeForge\visualizers`.

- **A widget, panel or visualizer shows up in the taskbar or sits on top of windows.** WetPaint adds a KWin rule for its windows (titles starting with `themeforge-`) automatically. If they still misbehave, run `themeforge --fix-windows` and restart them, or look for "ThemeForge widgets, panels and visualizers" in System Settings → Window Management → Window Rules.
- **Positioning is ignored.** Keep "Pin to exact position (runs through XWayland)" ticked. Native Wayland doesn't let apps choose where their windows go.
- **Discord doesn't change.** Plain Discord can't load themes. Install [Vencord](https://vencord.dev) or [Vesktop](https://github.com/Vencord/Vesktop), apply once, then turn on "ThemeForge" in Settings → Themes.
- **Spotify doesn't change.** Install [Spicetify](https://spicetify.app) first.
- **The now playing card or album-art mode shows nothing.** Run `playerctl metadata` in a terminal. If that's empty, your player doesn't expose MPRIS (enable it in the player's settings).
- **A visualizer doesn't appear.** Check that `cava` runs on its own, then look at `~/.config/themeforge/visualizers/<id>.log`.

## Contributing and releasing

See [CONTRIBUTING.md](CONTRIBUTING.md) for sharing themes, running the tests, publishing a release and setting up the COPR package.

## License

[MIT](LICENSE)

## More apps
- [BexHub](https://github.com/LibexiL/ForgeHub): install and update the Windows apps
- [RadarForge](https://github.com/LibexiL/RadarForge): weather radar for Windows and Linux
- [RadarForge for Android](https://github.com/LibexiL/RadarForge-Android): weather radar on your phone
- [SPC Helper](https://github.com/LibexiL/SPCForge): storm outlooks and watches
- [TremorTracker](https://github.com/LibexiL/QuakeForge): earthquake alerts
- [StarGazer](https://github.com/LibexiL/StarForge): what's worth seeing in the sky
- [AndroHome](https://github.com/LibexiL/AndroForge): Android launcher

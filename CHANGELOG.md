# Changelog

## [3.1.0] - 2026-12-31

ThemeForge is now called **WetPaint**. Your themes, profiles, panels and settings carry over.

### Changed
- New name and a new paint roller icon, on Windows and Linux.
- The `themeforge` command, the settings folder, and the color schemes it adds to Konsole, Windows Terminal, Discord and Spotify keep their old names, so nothing you've set up breaks.

## [3.0.1] - 2026-12-22

### Changed
- **Alt+Tab:** moving the mouse over a window no longer selects it. Click a window to switch to it.

## [3.0.0] - 2026-12-22

### Added (Windows)
- **Window effects**, like KDE Plasma on Nobara (new **Effects** tab, off until you turn it on):
  - **Minimizing:** Magic lamp (the window pours into its taskbar or dock icon), Shrink into the taskbar, Glide down or Fade.
  - **Restoring** plays the same effect backwards, out of the icon.
  - **Opening:** new windows Pop in, Glide up or Fade in.
  - The magic lamp is drawn from a snapshot of the window in 2 px rows, so its curve is smooth even for a full-screen window. The other effects use live pictures of the windows, so videos keep playing while they animate.
  - Windows minimized with an effect stay invisible until they're restored, so restoring never flashes the whole window up before the effect plays. They're shown again if the effects are switched off or stop unexpectedly.
  - Windows' own minimize animation is turned off while ThemeForge's is on, and turned back on when you switch it off.
  - A speed slider, and a preview that plays the chosen effect.
  - If ThemeForge is ever closed in the middle of an effect, the window is put back the next time it starts.
- **Alt+Tab switcher** in your theme's colors:
  - Five styles: live previews in a grid, **3D cover flow** (with a reflection), a **3D carousel** that rotates windows around a ring, a **3D flip stack** like Windows Vista's Flip 3D, or a compact row of icons.
  - The 3D styles glide smoothly from window to window and use pictures of each window, taken in the background when you leave a window and when Alt+Tab starts.
  - Hold Alt and press Tab (Shift+Tab goes back), or use the arrow keys or the mouse. Enter switches, Esc cancels and Delete closes the selected window.
  - A quick Alt+Tab tap switches straight to the last window without showing the switcher.
  - Win+Tab and Ctrl+Alt+Tab still open Windows' own views.
- **Dock**: a new panel type that works as an animated taskbar.
  - Shows pinned apps and everything that's open, grouped by app.
  - Icons pop in when an app opens and shrink away when it closes, grow under the mouse, bounce while an app is launching and glow when one needs your attention. A pill under the icon follows the active window.
  - Click to switch to an app (or minimize it if it's already in front); click again to go through its windows. Middle-click opens a new copy. Right-click to pin, unpin, close, or **End task** to force-quit an app that's stuck.
  - **Auto-hide** when the mouse moves away from it, or when a window covers it. Touch the screen edge to bring it back. It hides in the panel's entrance style (slide, fade or pop).
  - Can hide the Windows taskbar completely while it runs. The taskbar comes back when the dock stops, even after a crash.
  - Theming: icon size and spacing, what happens under the mouse (magnify, lift, both, glow or nothing), tiles behind the icons (rounded squares, circles or outlines), the open-apps marker (dots and an active pill, dots, a line, a glow or none), a line between pinned and open apps, launch bounce, and app names on hover (can be turned off). Plus every panel's background, opacity, colors, corner radius, padding, outline and shadow.
  - The Motion settings apply: entrance style for icons appearing and closing, animation speed, the breathing glow and shimmer, or animations off.
  - Sits on the top or bottom of any screen, above the Windows taskbar. Position, offset and screen changes apply while it's running.
  - Pinned shortcuts show the app's own icon, without the shortcut arrow.
  - **Drag icons to rearrange the dock.** The others slide out of the way, and the order is remembered for pinned and open apps.
  - Minimized windows pour into their dock icon.

### Faster
- **Visualizer glow** is drawn at a fifth of the size and blurred up, instead of drawing every shape three extra times. Glowing visualizers take about half the time per frame (blocks 12.8 → 6.0 ms, mirror wave 15.1 → 6.8 ms).
- **Silent visualizers stop redrawing**: once the screen is blank they don't repaint until sound comes back.
- **Panels and visualizers pause while a full-screen window covers them**, so they cost nothing while you're gaming or watching a video.
- **GPU usage on Windows** is read directly from Windows' performance counters, instead of starting a helper program every couple of seconds. NVIDIA GPU temperature readings are cached too.

## [2.9.0] - 2026-11-10

### Added
- **Choose what each visualizer listens to** (Visualizers tab → Audio → Listen to):
  - **Everything playing**, as before.
  - **A specific output device**, for example only your headphones.
  - **An input device**: a microphone, line-in or capture card.
  - **Windows only:**
    - **Only certain apps**: for example, just Spotify and your browser.
    - **Everything except certain apps**: for example, leave out Discord voice chat or a game.
    - Both use Windows' own per-app recording (Windows 10 version 2004 or newer). They follow apps as they start and quit, and include anything an app starts itself (browser tabs, for example).
    - **Pick…** lists the apps that are playing sound right now.
  - On Linux, device choice goes to cava (PulseAudio/PipeWire sources). Choosing apps isn't available there.
- The self-test checks that one app's audio can be recorded and lists the apps that are playing sound.

## [2.8.0] - 2026-11-10

### Added
- **Snapping while moving panels.** Drag a panel near another one and it snaps into line.
  - Matching left, right, top or bottom edges, or centers.
  - Side by side with an even 16 px gap, or touching.
  - The screen's edges and center.
  - Accent-colored guide lines show what it's lining up with.
  - Hold **Shift** to place a panel freely.
  - Snapped positions are saved exactly, not rounded to the 4 px grid, so lined-up panels stay lined up.

## [2.7.0] - 2026-11-10

### Added
- **Lyrics panel.** Shows the lyrics of whatever's playing, scrolling in time with the song.
  - The line being sung lights up and fills in word by word. Sung lines fade back, and the panel glides to each new line.
  - Click a line to jump to that part of the song.
  - Instrumental breaks show a breathing ♪.
  - Lyrics come from [LRCLIB](https://lrclib.net), a free and open lyrics database. Songs with only plain lyrics scroll along with the song instead.
  - Cleans up titles from browsers and YouTube ("Band - Song (Official Video)" by "BandVEVO") before searching.
  - Lyrics are cached once found. Songs with no lyrics are checked again after a day, or right away with "Search for the lyrics again" in the panel's right-click menu.
  - **Options:** text size, height, left or centered text, fill-in on or off, sung words in your text or highlight color, the song name above, and a timing adjustment for players that report the position early or late.
- The now playing data includes the album, which makes lyrics matches more precise.

## [2.6.1] - 2026-11-04

### Fixed
- **Windows:** Wallpaper Engine matching, album-art mode and tray actions failed with "'charmap' codec can't encode character". Background processes now always write their logs as UTF-8.
- The self-test checks that log output can contain symbols like ✓ and ♪.

## [2.6.0] - 2026-11-04

### Added
- **Match your Wallpaper Engine wallpaper** (Profiles tab, or from the tray menu).
  - When you pick a new wallpaper in Wallpaper Engine, ThemeForge builds a palette from it and applies it to everything you've ticked on the Apply tab. The wallpaper itself is left to Wallpaper Engine.
  - Finds Wallpaper Engine in any of your Steam libraries, or you can choose its `config.json` yourself.
  - With more than one monitor, you choose which monitor's wallpaper to follow.
  - Image wallpapers are read at full size. Video, scene and web wallpapers use their preview image.
  - Optional light palettes. If album-art mode is matching a song, the new palette waits until the music stops.
  - On Linux, it works with the Wallpaper Engine for KDE plugin.
- The self-test checks that GIF, JPEG, PNG and WebP images can be read, and reports whether Wallpaper Engine was found.

## [2.5.1] - 2026-10-30

### Fixed
- **Windows:** "Show desktop" (Win+D) hid panels and visualizers. They now stay visible on the desktop and drop back behind your apps when you switch back to them, the way Rainmeter skins do.
- **Windows:** the drives panel no longer lists USB sticks and install media unless you name them. The field is now labeled "Drives, e.g. C:, D:".
- **Windows:** CPU temperature isn't offered, because Windows can't report it without extra drivers. New system panels show disk usage instead.

## [2.5.0] - 2026-10-30

### Added
- **ThemeForge for Windows 10 and 11.** Download `ThemeForge-Setup.exe`, or the portable `ThemeForge-Windows.zip`. Neither needs Python.
  - **New targets:**
    - Windows colors: accent color, dark or light mode, and colored title bars, Start and taskbar.
    - Windows Terminal: a ThemeForge scheme set as the default.
    - Rainmeter: color variables for your skins.
  - **Targets that work on both systems:** wallpaper, Discord, Spotify (Spicetify), Starship and Vivaldi.
  - **Panels and visualizers** work as on Linux. They are attached to the desktop and kept out of the taskbar and Alt+Tab.
  - **Visualizers** listen to whatever your speakers are playing (WASAPI loopback), so nothing else needs installing.
  - **The now playing card and album-art mode** read the Windows media controls: Spotify, browsers, the Media Player app and more.
  - **The games launcher** reads `.lnk`, `.url` and `.exe` shortcuts, so Steam and Epic shortcuts work.
  - **System and drive panels** use Windows' own counters. GPU usage works for any GPU, including AMD and Intel.
  - **The installed version updates itself.** It downloads the new installer, checks its SHA-256 checksum, installs quietly and reopens with your panels and visualizers.
  - **Start at login** uses your user's Run key. The "Next profile" shortcut is Ctrl+Alt+Shift+T.
  - "Restore my original files" also puts back your accent color and light/dark mode.
- `--selftest [report.json]` checks the libraries, settings, stats, drawing, theme writers, audio and media, then writes a report.
- Every push is now tested and built on Windows by CI. The installer is built and installed, then the app tests itself.

### Fixed
- Text files are always read and written as UTF-8.
- Windows Terminal-style settings with a comment just before a closing bracket parse correctly.

## [2.4.0] - 2026-10-19

### Added
- **Five new panels:**
  - **Calendar**: click the arrows to change month (the grid slides), click the month name to jump back to today. Today glows.
  - **Countdown** to any date and time: digits roll like a flip clock as they change.
  - **Drives**: free space on every real drive, detected automatically, with animated bars that turn red past 90%.
  - **Network graph**: live download and upload, scrolling smoothly.
  - **Notes & to-do**: shows a Markdown file. Click a checkbox to tick it off; the change is saved to the file. Editing the file anywhere updates the panel.
- **CPU threads** for the system panel: one animated bar per thread.
- **Customize any panel:**
  - Background: solid, gradient, frosted glass or outline only.
  - Highlight color, font, text size and a drop shadow.
- **Motion options for any panel:**
  - Entrance: fade, slide up, pop in or none.
  - Animation speed and a breathing glow.
  - Fade out while the mouse is over it, so you can see the desktop behind.
- **Move panels by dragging them**: right-click a panel on the desktop, choose "Move this panel" and drop it where you want. The new position is saved and snapped to a 4 px grid.
- **Visualizers:**
  - A **particle fountain** style: sparks thrown up by the music fall back under gravity.
  - A **dot columns** style.
  - A **flowing colors** option that cycles the gradient over time.

## [2.3.1] - 2026-10-19

### Fixed
- Panels, visualizers and widgets showed up in the Plasma taskbar as blank "X" entries flagged as demanding attention, which kept an auto-hiding panel open.
  - ThemeForge now adds a KWin window rule for its desktop windows. The rule hides them from the taskbar, pager and Alt+Tab, keeps them below other windows, and stops them from taking focus.
  - The rule is added when the app opens and whenever a panel, visualizer or widget starts. `themeforge --fix-windows` adds it by hand, and "Restore my original files" removes it.

## [2.3.0] - 2026-10-18

### Added
- **Three new panels:**
  - **Clock**, in three styles: digital with a sweeping seconds ring, digital with a seconds bar, or analog with a smooth second hand.
  - **System gauges**: animated arc gauges for CPU, RAM, GPU, CPU and GPU temperature, and disk, plus a network speed row. NVIDIA GPUs are read with `nvidia-smi`, AMD GPUs from sysfs.
  - **Weather**: animated icons (turning sun, drifting clouds, falling rain and snow, lightning, a moon at night) and a 3-day forecast from wttr.in. Click the panel to open the full forecast.
- **Animations everywhere ThemeForge draws:**
  - Panels fade in, and colors blend smoothly whenever the palette changes (including in album-art mode).
  - Games launcher icons lift and glow on hover, and bounce with a ripple when clicked.
  - The now playing card crossfades album art, scrolls long titles, shows a small equalizer while playing, runs a light along the progress bar, and pulses the play button with the bass. It can also show the art as a **spinning record**.
  - An optional **animated shimmer outline** for any panel.
  - A per-panel "Animations" switch. With animations off, a panel only redraws when something changes.
- **Visualizers:**
  - Falling **peak caps**, held briefly before they drop.
  - A **spin** setting for the radial ring, the new orb and the frame.
  - A new **Orb** style: a glowing round wave.

### Changed
- Animation timers stop when nothing is moving, so idle panels use no CPU.

## [2.2.0] - 2026-10-18

### Added
- **Panels**, which are clickable desktop windows drawn in your palette:
  - A **games launcher** that shows every shortcut in a folder. It can copy shortcuts from your Desktop or pick apps and games from the app menu.
  - A **now playing card** with album art, a seekable progress bar and playback buttons.
  - Both can glow with the bass.
- **Album-art mode.** Your desktop recolors to match the cover of whatever's playing, and goes back to your own theme when the music stops.
- **Desktop profiles.** Save your palette, wallpaper, targets and which widgets, visualizers and panels are running, then switch in one click, from the tray, a keyboard shortcut, or `--profile` / `--next-profile`.
- **Tray icon** for profiles, themes and album-art mode. Middle-click switches to the next profile.
- **New app targets:**
  - Discord (Vencord, Vesktop, Equicord, BetterDiscord)
  - Spotify (Spicetify)
  - btop
  - Starship
  - Vivaldi (theme export)
  - Icon theme, with Papirus folder colors matched to your accent
- The KDE accent color is now set together with the color scheme.
- **Visualizers:** a new frame style that wraps around a panel, and a "glow with the bass" option for every style.
- **Widget blocks:** CPU temperature, GPU usage and temperature (AMD and NVIDIA), and a calendar.
- **Community themes:** 8 to start with, browsable and installable in the app. Themes can also be imported and exported.
- A Fedora/COPR package (`packaging/themeforge.spec`, `.copr/Makefile`).
- `--list-profiles` command-line option.

### Fixed
- Network widget labels showed boxes (missing ↓↑ glyphs). They now read "Download" and "Upload", and both labels can be edited.
- CPU, memory and network graphs in widgets drew as a sliver on some conky versions.
- "&" in some labels showed up as an underlined letter.

## [2.1.0] - 2026-10-18

### Added
- **Music visualizers.** You can run any number of desktop visualizers at once.
  - Six styles: bars, mirrored bars, LED blocks, wave, mirrored wave and radial ring.
  - Each gets palette-driven colors, stereo mode, placement per monitor, live editing while running, and start at login.
- **Auto-updater.** ThemeForge checks GitHub releases on startup and verifies the SHA-256 checksum before installing. Also available as `--update`.
- `--restore` and `--version` command-line options.
- `uninstall.sh`, and a one-line installer that downloads the latest release.

## [2.0.0] - 2026-10-18

### Added
- First public version:
  - Palette editor with built-in themes and wallpaper extraction.
  - Applies colors to kitty, cava, KDE Plasma, Konsole, the wallpaper and existing conky configs.
  - Block-based conky widget builder with live preview.
  - Backup and restore of every file ThemeForge changes.

# Changelog

## Unreleased

- **Safer Wi-Fi mode** (https://github.com/Dharma-09/dockly/issues/20): the panel no longer puts its token in URLs (the WebSocket sends it as a subprotocol, cover art uses the device cookie, and a phone on an old `?token=` link gets the cookie on its first request). The cookie is `Secure` over HTTPS. Settings -> Connect phone marks the Wi-Fi links **Unencrypted** and, when Tailscale is connected, marks it **Recommended** and uses it for the QR code.
- **macOS: jump to a window by its title, and Apple Music cover art** (https://github.com/Dharma-09/dockly/issues/30). `title:...` buttons and the Claude Code cards' jump-to-terminal now find windows through System Events (needs the one-time Accessibility permission). Apple Music's cover art shows in What's Playing and the island; Spotify covers are not shown because Spotify only gives an internet address.
- **Linux: Settings says what to install** (https://github.com/Dharma-09/dockly/issues/31). Settings -> Connect phone lists the missing tools for What's Playing (`playerctl`), volume (`wpctl` / `pactl` / `amixer`) and window jumping (`wmctrl` / `xdotool`), and explains that a Wayland session can only jump to XWayland windows. `/api/status` carries the same hints in `media_support.hints`. New "Linux setup" section in the README.
- **Fixed: a console window flashed every few seconds on Windows PCs with an NVIDIA driver** (https://github.com/Dharma-09/dockly/issues/53). `nvidia-smi` now runs without a window, and when it fails (driver installed but no usable GPU) Dockly asks it again only once a minute instead of every 3 seconds.
- **Arabic README** (`docs/translations/README.ar.md`) and an Arabic entry in every language bar.
- **Saved templates are checked** like the rest of your settings: your own template versions are refused if a page, card or button in them is not valid, and Settings escapes card positions and sizes when it draws them.
- **World clocks card** (Time & weather): two or three cities with their local time, a sun / moon for day or night there and the gap to the phone's own time ("+5 h", "-3 h · tomorrow"). Cities are `Name | Time zone`, one per line (the old `Name=Zone` lines still work); a misspelt zone shows "unknown zone" instead of breaking the card. Uses the browser's own time zone data, redraws once a minute and uses the phone's own 12 / 24-hour format until you set the **12-hour clock** option. Replaces the plain world clock from `widgets-more.js`; existing cards keep their cities, and Settings now shows them in the Cities box.
- **Click sound** (Settings -> Look -> **Click sound**, on by default): a soft button-press sound when you tap a button, made with Web Audio (no sound files). It works on every phone, including iPhones where the buzz no longer does (iOS 26.5+); it plays at the phone's media volume, even when the iPhone's silent switch is on.
- **Buzz when a button is done**: a button tap gives one light tick right away, then two light ticks when the PC has done it (or one longer buzz if it failed), so you know the action went through without looking at the screen. Needs a phone that can vibrate (Android) or iOS 17.4+. Switch it off for every phone in Settings -> Look -> **Buzz on tap**.
- **Browser button** (new button kind `browser`): opens your PC's default web browser and wears *its* logo and name (Chrome, Edge, Firefox, Brave, Opera, Vivaldi, Safari, Arc; found from Windows, macOS and Linux settings). In Settings -> Control Deck pick "Default browser" or a specific one. A press jumps to the browser if it is already open, a long-press opens a new window. Seven new browser logos.
- **Over 100 cards** (`panel/widgets-more.js`, 95 new): analog / binary / word / world clocks, day-week-month-year progress, countdown, moon phase; Pomodoro, interval timer, stopwatch, kitchen timer, breathing guide, counters, habit streak, water and mood trackers, checklist, flash cards, scoreboard, break reminder, alarm; dice, coin, magic 8-ball, decision wheel, quotes, facts, jokes, password maker, team splitter; ten animated backgrounds; calculator, unit converter, tip calculator, Morse; 20 extra PC readouts (per-core bars, network speed and data used, GPU temperature / load, video memory, busiest app...). The Settings palette now groups cards by category.
- **Gaming template** (two pages): GPU / CPU / memory monitor, play-time timer, K/D/A tracker, Steam, Discord, Epic, Game Bar, clip hotkey, Twitch; page 2 has GPU temperature, video memory, win / loss streak. New cards for gamers: respawn and bomb timers, rank points, map / loadout picker, cheat sheet, stream timer.
- Two new app logos (Epic Games, game controller).
- **README in 11 languages** (English plus Turkish, German, French, Spanish, Brazilian Portuguese, Russian, Japanese, Korean, Hindi, Simplified Chinese) in `docs/translations/`; Arabic and Italian are open as good first issues (https://github.com/Dharma-09/dockly/issues/33, https://github.com/Dharma-09/dockly/issues/34).
- New social preview image (Liquid glass look, the new logo) and a new 46-second demo video / GIF (Liquid glass, Claude approvals, Gaming, 100+ cards, System).

## 1.1.0 (2026-11-30)

The biggest update since 1.0: one-command install on Windows, macOS and Linux, a new look (Liquid glass), a redesigned System page, stacked media players, the Claude agents thread, per-phone permissions, a watchdog with a tray icon, and much lighter on the PC and the phone.

**Easy install on every PC**
- The website is now two pages: the home page (what it is, install, templates) and a new **Docs** page (commands, pairing, widgets, Control Deck, Claude Code, problems, privacy and security). The "Make it yours / Customize" section is gone
- **One command installs Dockly**: `irm https://raw.githubusercontent.com/Dharma-09/dockly/main/install.ps1 | iex` on Windows, `curl -fsSL .../install.sh | sh` on macOS / Linux, or `pipx install git+https://github.com/Dharma-09/dockly.git`. Dockly is now a normal Python package (`pyproject.toml`) with a `dockly` command
- New `dockly start` (hidden, kept alive by the watchdog), `dockly stop`, `dockly status`, `dockly open`, `dockly autostart` / `noautostart`; `dockly stop` only ever stops the Dockly that its own config points at
- An installed copy keeps your layout, phone keys and logs in your user folder (`%APPDATA%\Dockly`, `~/Library/Application Support/Dockly`, `~/.config/dockly`), so upgrading never touches them
- CI builds the package, checks that no private file is inside, installs it into a fresh environment, starts it and stops it, on Linux, Windows **and macOS**

**Works on macOS and Linux, not only Windows**
- Volume: macOS (`osascript`), Linux (PipeWire `wpctl`, PulseAudio `pactl` or ALSA `amixer`)
- What's Playing + controls: macOS (Spotify and Apple Music through AppleScript), Linux (any MPRIS player through `playerctl`), with the stacked player cards and one-player-at-a-time
- Jump to an open window: Linux X11 (`wmctrl` / `xdotool`), macOS app activate
- Phones: iOS / iPadOS 15+ and Android 7+ (Chrome 88+). An older browser now shows a clear "too old" note instead of a black page

**Security and control**
- The pairing link (`/pair?code=`) no longer spends the code when it is merely opened: link previews, prefetching and a second look can't burn it any more. The page claims the code itself, with a POST
- Rate limits are per phone / per client IP instead of shared, and only failed pairing tries count, so one noisy device (or a stranger guessing codes) can't lock the others out
- Each paired phone can be **Full control**, **Buttons only** (no commands or hotkeys, no Claude control) or **View only**, and can **forget itself after 7 / 30 / 90 idle days**
- **Recent activity** in Settings -> Connect phone lists the last buttons pressed on your phones (the button's name, never the command)
- Scripts and styles now declare UTF-8, so a label like "Terminal" with an arrow can never turn into mojibake

**Reliability**
- `dockly start` and auto-start now run the agent under a **watchdog**: it restarts a crashed agent, restarts one that stops answering, and shows a **tray icon** (open settings / restart / quit) when `pystray` is installed. Settings shows uptime and the last restart reason; new `/api/health`
- CI now also runs on **Windows**, with smoke tests for window focus, media, volume, processes and system actions
- The panel's files are requested as `file.js?v=<build>` and cached for good: reopening the page downloads nothing
- Phones that report little memory switch to Battery saver by themselves
- Claude agents thread: shows what each tool printed (short) and the size of Edit / Write changes
- Settings: the Claude Code help text no longer says the phone powers are off by default

**Faster and lighter (PC and phone)**
- The panel's files and data are compressed on the way to the phone: 269 KB -> 76 KB for a first load
- The live feed only sends what changed, and ignores ticking "x min ago" counters: about 8 KB/s -> about 1 KB/s per phone (roughly 28 MB/hour -> 4 MB/hour)
- The PC only measures network, GPU, disks, processes and battery when a card on a page shows them, and only asks Windows what is playing when a What's Playing card or the pill is on
- The speakers' volume interface is opened once instead of every second: the agent went from about 9 % to about 3 % of one CPU core while a phone was connected
- Media is polled twice a second instead of four times
- The phone skips drawing while its screen is off or dimmed to the clock, and catches up when it wakes
- New **Battery saver** switch (Settings -> Look): no blur, no moving colour backdrop, no weather sky
- Every page works in portrait and landscape: the System dashboard stacks into one scrolling column, and a card can now declare how much room it needs in portrait
- Starting a player pauses the others in the same request, so the switch is instant
- Clean-up: removed an unused constant

**Look and feel**
- **Only one player at a time:** when Spotify and a YouTube video (or any two players) are both playing, starting one pauses the other, whether you start it from the phone or on the PC. Switch it off in Settings -> Look -> Phone behaviour
- **Stacked media card:** when two players are open at once (Spotify and YouTube in a browser, say) the What's Playing cards show a small dot pill and a stacked edge. Swipe the card sideways, or tap a dot, to choose which player you see and control. Play/pause, skip, seek, shuffle and repeat go to the player you picked
- The vertical volume bar is grey until you touch it, then lights up in your accent colour and fades back to grey a moment after you let go
- **Claude agents: tap an agent to read its conversation.** A thread view shows the recent messages (you and Claude), the tools Claude ran, its model, context, tokens and git branch, and refreshes by itself. **Open on PC**, **Fork** and **Stop** are in there (tapping an agent used to open its window straight away)
- Media card (What's Playing + Volume): the volume bar moved to the left and a scrollable **Playlists** list sits on the right. In portrait the list opens from a button
- **Playlists** on the What's Playing cards: a small button opens your list of Spotify and YouTube playlists; tap one to play it on the PC. Set the list per card in Settings (one `Name | link` per line). Only Spotify and YouTube playlist links are ever opened, and the phone sends the link, never a command
- Liquid glass: the colour shapes behind the cards now drift slowly on their own, and they follow your accent colour
- New card style **Liquid glass** (Settings -> Look): Apple-style frosted, refractive cards with a soft highlight over a colourful, slowly moving backdrop. A **Glass transparency** slider (default 50 %) sets how see-through the glass cards are
- Redesigned **System** template: one dashboard with every metric on screen at once (CPU graph and per-core bars, busiest apps, Memory, GPU, Network, Disks, this PC) and the six buttons in a slim strip. Tap a tile for a full-card view, tap again to go back
- Swipe up / down now also works when your finger starts in the middle of a card, not only at the screen edges
- The demo video on the landing page and in the README is now about 1 MB instead of 14 MB (same video, 720p), and the first 8 seconds are cut (now 23 seconds), so it starts playing straight away
- Weather card: an animated sky. Clouds drift across, rain and snow fall, storms flash, and after dark it turns to night with a crescent moon, darker clouds and twinkling stars. Day or night comes from your location's sunrise and sunset. Untick **Animated sky** in the card's options to keep it still
- Swipe up or down (as well as left or right) to change page; up / down is left to scrolling when the page or the list under your finger scrolls
- The page name now shows in small text above the dots when you swipe
- Month calendar: today's date stays readable on a light accent colour (dark number on a light accent, white on a dark one)

**Claude Code control**
- Approving permission requests and starting sessions from the phone are now on by default for paired phones (switch either off in Settings -> Look). Dockly adds its one approval hook to Claude Code when it starts, so a new session is not told to "switch it on" (backup kept, removable in Settings)

**Claude Code template (new)**
- Agents card: every running session with model, context fill and tokens used; tap one to open its window
- Usage card: tokens in the last 5 hours / 7 days (optional budgets), read from your own transcripts
- Approvals card: Claude's permission requests appear on the phone (Allow / Allow for this session / Deny) through Claude Code's PermissionRequest hook; if nobody answers, Claude asks in the terminal as before
- New session card and Fork button: start or fork a background session with a chosen model, effort and permission mode (never "bypass permissions"); stop background sessions from the phone
- Settings -> Look can switch each phone power off and remove the one hook entry Dockly adds to `~/.claude/settings.json` (backed up)

**Hardening found by the new test pass**
- A model name starting with `-` could have been read as a command-line option; the launcher now refuses it
- Settings backups keep the first copy; a flood of fake requests is capped
- Every response now forbids framing and content sniffing; a test checks that every route demands a token and every admin route refuses other computers
- No more long harmless tracebacks in the log when a phone drops off Wi-Fi

- Fix: the Weather card showed "WX is not defined" (its drawing code was deleted by mistake)
- Fix: a damaged `config.json` was silently replaced by defaults; it is now kept as `config.broken-<time>.json`
- New: Settings -> Connect phone has a **Save & restart Dockly** button and explains that Wi-Fi is off by default
- Settings links opened from another page (chat, docs, mail) work again; the anti drive-by guard still blocks everything else cross-site
- New installs no longer accept the old reusable "token in the link" on the phone port
- Shows "Windows 11" instead of "Windows 10" on Windows 11
- Tests (pairing, auth, admin guard, validation, config safety) and an undefined-name lint now run in CI

## 1.0.0 (first public release)

Dockly turns an old phone into a desk dashboard and control deck for your PC.

**Dashboard**
- Flip clock (default) or classic digits, weather that follows your PC's location, month calendar, sand-timer focus timer, checklists
- Interactive System monitor (CPU per core, Memory, GPU, Disks, Apps), battery and network cards
- What's Playing with progress scrubbing, skip, shuffle/repeat and a vertical volume slider; next/previous for YouTube in the browser
- Claude Code sessions card (working / needs you / done) and a GitHub card (open PRs with review and CI status, latest commits)

**Control Deck**
- App buttons that jump to the window or browser tab that is already open (long-press opens a new one), plus hotkeys, media keys, lock and sleep
- Safer sleep (no replayed requests after wake)

**Templates and editor**
- Five templates (Desk, Entertainment, Coding, Productivity, System), drag-and-resize grid editor, multiple pages, themes, live preview, undo/redo
- Your edits to a template page are remembered as your own template defaults
- The editor refuses to overwrite a newer layout with an out-of-date page

**Connecting**
- One-time QR pairing over Wi-Fi, USB (adb) or Tailscale; per-phone device tokens that can be revoked
- Start at Windows login (`dockly autostart`), single instance, one `dockly` command

**Performance**
- Fast process listing, cached volume and session reads, no endless animations or blur on the phone, haptic taps

**Docs**
- GitHub Pages guide, README, SECURITY.md, CONTRIBUTING.md, issue and PR templates, CI

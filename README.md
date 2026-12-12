<p align="center"><b>English</b> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.tr.md">Türkçe</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.de.md">Deutsch</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.fr.md">Français</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.es.md">Español</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.pt-BR.md">Português (Brasil)</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.ru.md">Русский</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.ja.md">日本語</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.ko.md">한국어</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.hi.md">हिन्दी</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.zh-CN.md">中文 (简体)</a> · <a href="https://github.com/Dharma-09/dockly/blob/main/docs/translations/README.ar.md">العربية</a></p>

<p align="center"><img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/logo-animated.svg" width="128" alt="Dockly logo: four tiles that shuffle and settle back"></p>

# Dockly: turn an old phone into a desk dashboard + control deck for your PC

> [!NOTE]
> **This is a fork** of [Dharma-09/dockly](https://github.com/Dharma-09/dockly) that turns the phone into a fuller **Claude Code control deck**. Everything below this note is the original README.
>
> **What this fork adds**
> - **Claude page.** Swipe to it. Each running Claude Code session gets a big key colour-coded by status: yellow = needs you, blue = working, green = done, red = error, dim = idle. Tap a key to bring that session to the front on the PC.
> - **Approve / Reject** pending permission requests from the phone, and **⌨ Type** a message straight into a session. Typing goes into the session's own console window, so it works with the window minimised or in a background tab and never steals focus.
> - **Clawd**, a pixel pet whose mood follows your sessions (napping, working, needs you, done, a little courtroom for risky commands, a ghost for deletes), with 5-hour and weekly token usage bars.
> - **Activity feed**, a card that shows what a session is doing right now, newest first: commands it ran (with a line of output), files it edited (+/− lines), searches and reads. It follows the session that needs you or is working; tap a chip to pin one.
> - **Verse of the Day**, a New King James Version verse (65 built in, works offline) that changes daily or hourly; tap for another. Add your own verses in Settings, or show only yours. *Scripture taken from the New King James Version®. Copyright © 1982 by Thomas Nelson. Used by permission. All rights reserved.*
> - **Auto-snap.** When a session newly needs you, the phone jumps to the Claude page and wakes from its dimmed clock.
> - **Upright layout.** With the phone standing up, the session keys take the full width, Clawd gets a big full-width card, short pages fill the screen, and a row of small buttons (e.g. Lock + Sleep) stretches to fill its row.
> - **Big preview in Settings.** A **⤢ Big preview** button beside *Live preview* pops the phone out large, lying down or upright, with page buttons. It shows unsaved edits as you make them; Esc closes it.
> - **Permissions.** A phone paired with the *buttons* role may Approve/Reject and Type; starting new sessions still needs the *full* role.
>
> **Install this fork** (needs Python **3.12**, because the `winsdk` dependency has no wheels for newer Pythons):
> ```powershell
> git clone https://github.com/S0m3ThingFuNNy/dockly.git
> pipx install --python 3.12 --editable .\dockly
> dockly start
> ```
> Then add the **Claude session keys** and **Clawd** cards to a page in Settings. The fork's panel code lives in `panel/widgets.local.js` and `panel/extra.local.css`, so it stays separate from upstream changes (an editable install serves them straight from the clone).
>
> **Add your own card.** A card is a small block of JavaScript in `panel/widgets.local.js`, plus CSS in `panel/extra.local.css` if it needs styling. This is the whole recipe:
> ```js
> (function () {
>   const W = window.DOCKLY_WIDGETS; if (!W) return;
>   W.hello = {                                   // "hello" is the card's type, saved in your layout
>     title: "Hello", icon: "👋", cat: "Fun",       // how it appears in Settings > Add a card
>     size: { w: 4, h: 2 },                         // default size lying down (the grid is 12 x 6)
>     portrait: { cols: 4, rows: 1 },               // optional: size when the phone stands upright (4 columns)
>     defaults: { name: "friend" },
>     fields: [{ key: "name", label: "Who to greet", type: "text" }],   // text, number, bool, select, lines
>     mount(el, o) {                                // draw the card; o = its settings
>       el.innerHTML = `<div class="label">Hello</div><div class="big">Hi, ${o.name}!</div>`;
>       const t = setInterval(() => {}, 60000);     // timers are fine...
>       return () => clearInterval(t);              // ...return a cleanup so they stop when the page changes
>     },
>     // update(m, el) { }                          // optional: called with live PC data every second
>   };
> })();
> ```
> Save the file, refresh Settings, and the card appears in the card list; the **⤢ Big preview** shows it at the phone's real size before you press Save. The phone picks it up the next time the panel reloads. To get live Claude data in `update(m, el)` (`m.cc`), the type name must start with `cc`. The built-in cards in this file (`verse`, `ccfeed`, `cckeys`, `ccpet`) are fuller examples.

<p align="center">
  <a href="https://dharma-09.github.io/dockly/"><img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/social-preview.png" alt="Dockly: an old phone as a desk dashboard and control deck" width="820"></a>
</p>

<p align="center">
  <a href="https://github.com/Dharma-09/dockly/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/Dharma-09/dockly?style=social"></a>
  <a href="https://github.com/Dharma-09/dockly/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Dharma-09/dockly?color=4f9dff"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <img alt="Windows, macOS, Linux" src="https://img.shields.io/badge/PC-Windows%20%7C%20macOS%20%7C%20Linux-0078d4"> <img alt="iPhone and Android" src="https://img.shields.io/badge/phone-iPhone%20%7C%20Android-3ddc97">
  <img alt="No cloud, no account" src="https://img.shields.io/badge/cloud-none-3ddc97">
</p>

<p align="center">
  <a href="https://dharma-09.github.io/dockly/#demo"><img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/dockly-demo-poster.jpg" width="80%" alt="Watch the Dockly demo video (1 minute 37 seconds)"></a><br>
  <a href="https://dharma-09.github.io/dockly/#demo"><b>Watch the 90-second demo</b></a> (or <a href="https://github.com/Dharma-09/dockly/raw/main/docs/media/dockly-demo.mp4">download the MP4</a>)
</p>

**Put a spare phone on your desk and see everything at a glance: the time, weather, what's playing, your PC's CPU and memory, your Claude Code sessions and GitHub pull requests. Tap its big buttons to open apps, switch windows, control the volume, lock or sleep your PC.** Free, no account, nothing leaves your network.

A free Stream Deck alternative: an old phone dashboard for your PC, with a built-in Claude Code monitor.


<p align="center">
  <img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/panel-coding-coding.png" width="49%" alt="Coding page"> <img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/panel-system-system.png" width="49%" alt="System page">
</p>
<p align="center">
  <img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/panel-entertainment-entertainment.png" width="49%" alt="Entertainment page"> <img src="https://raw.githubusercontent.com/Dharma-09/dockly/main/docs/img/panel-productivity-calendar.png" width="49%" alt="Calendar page">
</p>

## Install (one command)

**You need:** a PC (Windows, macOS or Linux) with [Python 3.10 or newer](https://www.python.org/downloads/), and a phone with a modern browser (iPhone / iPad with iOS 15+, or Android with a current Chrome). Nothing else: no account, no cloud.

**Windows** - open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/Dharma-09/dockly/main/install.ps1 | iex
```

**macOS / Linux** - open a terminal and paste:

```sh
curl -fsSL https://raw.githubusercontent.com/Dharma-09/dockly/main/install.sh | sh
```

That installs Dockly for your user (with [pipx](https://pipx.pypa.io), no admin rights), starts it in the background and opens the **Settings page** at `http://127.0.0.1:8766/settings/`. Prefer to do it by hand? `pipx install git+https://github.com/Dharma-09/dockly.git` and then `dockly start`.

Then, in Settings:
1. **Pick a look:** press **Templates**, choose one (Desk, Entertainment, Coding, Claude Code, Productivity, System or Gaming) and press **Save**.
2. **Connect your phone:** open the **Connect phone** tab, switch on **Allow phone over Wi-Fi** and press **Save & restart Dockly**. Scan the QR code with the phone's camera (same Wi-Fi). On an iPhone tap Share -> **Add to Home Screen** for a full-screen app; on Android open the link in Chrome and choose **Install app** (or use the Dockly Android app).

Prefer pictures? Open the **[website](https://dharma-09.github.io/dockly/)**, and read the **[docs](https://dharma-09.github.io/dockly/docs.html)** for pairing, every widget, the Control Deck, Claude Code and troubleshooting.

<details><summary>Installing from the source folder instead (developers)</summary>

Click **Code -> Download ZIP** and unzip it (or `git clone https://github.com/Dharma-09/dockly`), then double-click **`dockly.bat`** on Windows or run `./dockly.sh` on macOS / Linux. It creates its own Python environment on the first run.
</details>

## What works where

| PC | Dashboard, Settings, layouts, buttons (apps, links, hotkeys, lock, sleep), Claude Code cards | Volume | What's Playing + controls | Jump to an open window |
|---|---|---|---|---|
| **Windows 10 / 11** | yes | yes | Spotify, YouTube in a browser, VLC... (all players, stacked) | yes (any app or browser tab) |
| **macOS 12+** | yes | yes | Spotify and Apple Music, with Apple Music's cover art (allow the one-time Automation prompt) | apps (`proc:Name`) and window titles (`title:...`, needs Accessibility) |
| **Linux** (X11 / Wayland) | yes | PipeWire, PulseAudio or ALSA | any MPRIS player through `playerctl` (`sudo apt install playerctl`) | X11 with `wmctrl` or `xdotool`; on Wayland only XWayland apps (see [Linux setup](#linux-setup)) |

| Phone / tablet | Works with |
|---|---|
| **iPhone / iPad** | iOS / iPadOS 15 or newer (iPhone 6s and later), in Safari or as a Home Screen app |
| **Android** | Android 7+ with a current Chrome (version 88+), as a web app, or the Dockly Android app (WebView, scans the QR code) |
| **Anything else** | any recent browser: a Fire tablet, a laptop, an old netbook |

**macOS permissions (one time).** The first time Dockly reads Spotify or Apple Music, macOS asks whether Terminal (or Python) may control it: click **OK** (System Settings -> Privacy & Security -> **Automation**). Jumping to a window by its title, and jumping to the terminal of a Claude Code session, needs **Accessibility**: add Terminal (or the app you start Dockly from) in System Settings -> Privacy & Security -> **Accessibility**. Without it, `proc:Name` buttons still bring the app forward.

An older browser shows a short "too old" note instead of a black page. Windows is the most complete platform; the macOS and Linux parts are covered by automated tests on macOS and Ubuntu, and real-world reports are welcome (open an issue).

### Linux setup

The dashboard, Settings, buttons and Claude Code cards need nothing extra. For media, volume and window jumping, install the tools for your desktop (Settings -> Connect phone lists whatever is still missing):

| Feature | Debian / Ubuntu | Fedora | Arch |
|---|---|---|---|
| What's Playing + controls (any MPRIS player: Spotify, VLC, browsers, mpv...) | `sudo apt install playerctl` | `sudo dnf install playerctl` | `sudo pacman -S playerctl` |
| Volume + mute | PipeWire: `wireplumber` (usually there already) · PulseAudio: `pulseaudio-utils` · ALSA: `alsa-utils` | `wireplumber` / `pulseaudio-utils` / `alsa-utils` | `wireplumber` / `libpulse` / `alsa-utils` |
| Jump to an open window | `sudo apt install wmctrl` (or `xdotool`) | `sudo dnf install wmctrl` | `sudo pacman -S wmctrl` |
| Lock / sleep | `loginctl lock-session` and `systemctl suspend` (part of systemd) | same | same |

**Wayland** (the default on recent GNOME and KDE): Wayland does not let one app list or raise another app's windows, so jumping to a window only works for apps running through XWayland (many Electron apps, games, older toolkits). A button for any other app opens the app again instead. What's Playing, volume and everything else work the same on X11 and Wayland. Tested with the mocked tools in CI on Ubuntu; reports from real X11 and Wayland desktops are welcome.

## Everyday use

| Command | What it does |
|---|---|
| `dockly start` | Run Dockly hidden in the background (it restarts itself if it crashes) and open Settings |
| `dockly` | Run it in this window instead (Ctrl+C stops it) |
| `dockly stop` / `dockly status` | Stop it / is it running? |
| `dockly open` | Open the Settings page |
| `dockly autostart` / `dockly noautostart` | Start Dockly when you log in to Windows / turn that off |

Settings is always at `http://127.0.0.1:8766/settings/` on your PC. Your layout and phone keys are kept in your user folder (`%APPDATA%\Dockly`, `~/Library/Application Support/Dockly` or `~/.config/dockly`), so updating Dockly (`pipx upgrade dockly`) never touches them.

## What you get

| | |
|---|---|
| **Over 100 cards** | Clocks (flip, analog, binary, word, world), focus tools (Pomodoro, stopwatch, kitchen timer, breathing guide, habit streak, water and mood trackers, checklist), fun (dice, coin, wheel, quotes), animated backgrounds (matrix, aurora, fireplace, lava lamp...), handy tools (calculator, unit converter), 20 more PC readouts (GPU temperature, per-core CPU, speed, busiest app...) and **gaming** cards (play-time timer, K/D/A, win-loss streak, respawn and bomb timers). Add them from the Settings palette |
| **Dashboard** | A flip clock (or classic digits), weather for where you are (a live sky: clouds drift by, rain and snow fall, a moon and stars at night), a month calendar like the iPhone one, a sand-timer focus timer and checklists |
| **World clocks** | Two or three cities at a glance ("is it a good time to call London?"): local time, a sun or moon for day or night there, and "+5 h" / "-3 h" against your phone. Set them as `London \| Europe/London`, one per line, in the card's options |
| **System monitor** | The **System** template shows everything at once: a CPU graph with every core, your busiest apps, Memory, GPU, Network, Disks and battery. Tap a tile for a full-screen view, tap again to go back |
| **What's Playing** | Spotify, YouTube, VLC and more: drag the progress bar, skip, shuffle, repeat, and slide the volume up and down. Next/previous work for YouTube videos in your browser too. With two players open (Spotify and YouTube, say) the card becomes a **stack**: dots show how many, swipe sideways to pick which one you control, and starting one pauses the other. A **Playlists** button lists your Spotify and YouTube playlists (add them in the card's options) and plays one on the PC |
| **App buttons** | Tap an app or website: if it's already open Dockly jumps straight to it, otherwise it opens. **Long-press** to open a new window or tab. A **Browser** button opens your PC's default browser and shows its logo (pick another browser in Settings). Also hotkeys, media keys, lock and sleep |
| **Claude Code sessions** | See which Claude Code sessions are working, which need you, and what Claude said last |
| **Claude Code control** | The **Claude Code** template: every agent with its model and how full its context is, tokens used per session / last 5 hours / last 7 days, tap an agent to read its conversation (messages, tools used, model, context, branch) and open, fork or stop it, answer Claude's permission requests from the phone (Allow / Allow for session / Deny), and start or fork background sessions with the model, effort and permission mode you pick. Approving and starting are **on by default** for phones you paired (switch either off in Settings -> Look); Dockly adds its one hook entry to Claude Code when it starts, with a backup |
| **GitHub** | Open pull requests (with review and CI status) and the latest commits of the repo you are working on |
| **Control who can do what** | Each paired phone can be Full control, Buttons only (no commands or hotkeys) or View only, can forget itself after idle days, and a Recent activity list shows what was pressed. Dockly runs under a watchdog with a tray icon, so a crash is restarted |
| **Your own layout** | Drag and resize cards, add pages (swipe left / right or up / down to change; the page name shows above the dots), change colours, pick **Liquid glass** cards (Apple-style frosted glass over a moving colour backdrop, with a transparency slider), undo and redo, live preview |
| **Gentle on batteries** | No cloud and light on both the PC and the phone: files are compressed, the live feed only sends what changed (about 1 KB/s), the PC only measures what a card on screen needs, and the phone stops drawing when its screen is off. Optional dimming when idle and a **Battery saver** switch |

## Connect your phone

| Way | Best for | How |
|---|---|---|
| **Wi-Fi** | Easiest | Settings -> **Connect phone** -> scan the QR code |
| **Tailscale** | Use it from anywhere (mobile data, office Wi-Fi) | Install [Tailscale](https://tailscale.com) on the PC and the phone, then use the Tailscale link or QR in the same tab |
| **USB cable** (Android) | No Wi-Fi at all | Turn on USB debugging, plug in, run `scripts\usb.ps1`, open the USB link |

A QR code works once and expires after 10 minutes. To remove a phone, or sign every phone out, use Settings -> Connect phone.

## Make it yours

- **Templates:** Settings -> **Templates** -> **Add** keeps your pages, **Replace** starts fresh. Whatever you change on a page is remembered as your version of that template.
- **Buttons:** open the **Control Deck** tab to add or edit buttons (open a website, start an app, press a hotkey, lock or sleep the PC). Each button has a **Test** button.
- **Weather:** by default it follows your PC's location. Turn that off in the widget's options to pick a city. The card shows day or night and animates the sky; untick **Animated sky** in the card's options for a still picture.
- **GitHub card:** install the [GitHub CLI](https://cli.github.com) and run `gh auth login` once. The card then shows the repo of your latest Claude Code session, or any repo you type in.

## Privacy

Everything runs on your own PC and network: no account, no cloud, no tracking. The weather card is fetched by your PC from [Open-Meteo](https://open-meteo.com), and when it follows your PC's location it asks a public IP-location service (ipwho.is, ipapi.co as a backup) for your city: turn that off in the card's options and pick a city to avoid it. The GitHub card uses your own `gh` login. Only pair phones on networks you trust, or use Tailscale. Details in [SECURITY.md](https://github.com/Dharma-09/dockly/blob/main/SECURITY.md).

## Problems?

- **The phone can't connect:** are the phone and PC on the same Wi-Fi? Is Wi-Fi mode on in Settings (then Save and restart Dockly)? Allow port 8765 if Windows Firewall asks. Or use Tailscale.
- **Weather says "unavailable":** your PC needs internet. Reload the phone page.
- **GitHub card is empty:** install the GitHub CLI and run `gh auth login`.
- **A button does nothing:** try its **Test** button in the Control Deck tab.
- **Lost a phone?** Settings -> Connect phone -> remove it, or **Sign out ALL phones**.

Found a bug or have an idea? [Open an issue](https://github.com/Dharma-09/dockly/issues/new/choose).

## Star history

<a href="https://star-history.com/#Dharma-09/dockly&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=Dharma-09/dockly&type=Date&theme=dark" />
    <img alt="Star history chart for Dharma-09/dockly" src="https://api.star-history.com/svg?repos=Dharma-09/dockly&type=Date" />
  </picture>
</a>

If Dockly is useful to you, a ⭐ helps others find it.

## Contributing and license

Want to help? Read [CONTRIBUTING.md](https://github.com/Dharma-09/dockly/blob/main/CONTRIBUTING.md) (good first contributions: a new card, a template or an app logo; run `python scripts/check.py` before you open a pull request) and the [Code of Conduct](https://github.com/Dharma-09/dockly/blob/main/CODE_OF_CONDUCT.md). Dockly is free software under the [MIT License](https://github.com/Dharma-09/dockly/blob/main/LICENSE).

# Security

Dockly runs on your own PC and network. This page explains how it protects you and how to report a problem.

## Model
- **No cloud.** Nothing is sent to a Dockly server (there isn't one). The weather widget is fetched by your PC from Open-Meteo; with "follow this PC's location" it also asks a public IP-location service (ipwho.is, ipapi.co) for your approximate city. Pick a city instead to avoid that. The GitHub widget uses your own `gh` login.
- **Commands live on the PC.** A phone only sends an action id (for example `a2`); what that action does (open an app, run a command, press keys) is defined on the PC and never sent to the phone.
- **Two ports.** The phone port (default 8765) serves the panel and a device-authenticated API. Settings and pairing are on `127.0.0.1:8766` only and also reject cross-site requests (Host / Origin / Sec-Fetch-Site checks).
- **Pairing.** A one-time code (valid once, 10 minutes) turns into a long-lived device token stored as an HttpOnly cookie; the agent stores only a hash. Opening the pairing link does not spend the code (the page claims it with a POST), and only failed tries count against a client's rate limit. Remove a phone, sign all phones out, set a phone to "Buttons only" / "View only", or let it be forgotten after idle days, all in Settings. Settings also lists the last buttons pressed (name only).
- **Settings validation.** Every save is whitelisted and type-checked, and rate limits protect the action endpoints. Saves from an out-of-date editor page are refused.
- **Claude Code control is on by default for paired phones.** Answering Claude's permission requests and starting sessions from the phone are on out of the box (switch either off in Settings) and only phones you paired can use them. At start-up Dockly adds its approval hook to Claude Code if the `claude` command is found. Approving a request lets Claude run that command on your PC, so treat a paired phone like your keyboard. Sessions started from the phone use your own project folders and never "bypass permissions". "Allow for this session" lasts until that session ends and is never written to disk. The hook entry is the only change Dockly makes to Claude Code's settings (a backup is kept) and you can remove it in Settings.
- **Plain HTTP on your LAN.** Anyone on the same network who gets a valid device token could control your PC, so only pair on networks you trust. For other networks use [Tailscale](https://tailscale.com) (WireGuard-encrypted). Settings marks the Wi-Fi links **Unencrypted** and makes the Tailscale link the QR's default when Tailscale is connected. The panel never puts the token in a URL: the WebSocket carries it as a subprotocol, cover art loads with the cookie, and a phone that signed in with an old `?token=` link is given the cookie on its first request. The cookie is marked `Secure` when the request arrives over HTTPS (for example through a TLS proxy). The one exception is an iPhone Home Screen app opened from an old `?token=` link, which keeps that link because iOS gives it its own storage.

## Keep your install private
`agent/config.json` (your layout and device tokens), `*.local.*` files, `agent/dockly.log` and the `private/` folder are git-ignored. Never commit them or paste tokens into issues.

## Reporting a vulnerability
Please **do not open a public issue or pull request** for a security problem. Use GitHub's private reporting: **Security -> Report a vulnerability** on this repository ([direct link](https://github.com/Dharma-09/dockly/security/advisories/new)). Include what you found, how to reproduce it and the impact.

- You get a first reply within **3 days** and a fix plan or a fix within **14 days** for a confirmed problem.
- We fix it privately, release, then publish an advisory and credit you (if you want).
- Good-faith research on your own PC, phone and network is welcome. Do not test against other people's machines.

Supported version: the latest release.

## How the project itself is protected
- **Reviews:** `main` accepts changes only through pull requests with a passing CI and a code-owner review. The installers, CI files and dependency lists are reviewed by the maintainer only.
- **Checks on every pull request:** tests on Windows, macOS and Linux, lint, a secret / private-file / invisible-character scan, a dependency vulnerability review, CodeQL, and a check that a person (not a bot or an AI agent) wrote it. First-time contributors' workflows need a maintainer's approval before they run.
- **Supply chain:** GitHub Actions are pinned to exact commits and updated by Dependabot; workflows get a read-only token by default; releases are built in CI with build provenance and published to PyPI with Trusted Publishing (no stored password).
- **Secrets:** secret scanning with push protection is on, and CI scans every change for tokens and keys.

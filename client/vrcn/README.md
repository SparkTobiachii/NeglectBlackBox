# VRCN host (Windows)

The Neglect companion program for VRChat, stage 1: a native window (Python 3.13 + PySide6, PyInstaller onedir, Inno Setup) that holds the device key,
the Discord link, the updater and the loader of the signed Neglect package (stage 2). **No Neglect logic and no Neglect data live in this folder.**
The successor of the Black Box reader (`client/blackbox_reader`): same device key, same approval.

## For staff (install and use)
1. Get `VRCN-Setup.exe` (GitHub release `vrcn-v<version>` of `ztvx/NeglectBlackBox`, or the Black Box reader updates itself to it when the DEV owner
   switches the reader bridge on). It installs per user into `%LOCALAPPDATA%\VRCN`, starts with Windows and sits in the tray. An installed Black Box reader
   is removed by the installer; its approval is taken over (`device.json` is copied from `%APPDATA%\NeglectBlackBox`).
2. On the first start your browser opens once: **log in with Discord**. That proves who sits at this PC. The DEV owner approves the PC in the dashboard
   (Black Box > Devices). Until then the window shows the Status page only.
3. After the approval (and the right `dept_vrcn`) the program fetches the signed Neglect package from the bot, checks it (SHA-256, Ed25519 signature,
   file list, contract version) and loads it: the navigation fills with Personal / Neglect / Tools. When the approval is withdrawn or you leave the staff
   team, the package, the Neglect database and the caches are deleted from the PC at the next check-in and the program restarts in stage 1.
4. **Ctrl+Shift+N** shows / hides the window (setting `host.hotkey` in `%APPDATA%\VRCN\settings.json`, taken over from the reader). The X and Esc hide it
   to the tray; **Quit VRCN** is in the tray menu. The status bar has five lamps: VRChat running, VRChat API, pipeline socket, bot, recorder.
5. The program updates itself: every 5 minutes it asks the bot (`/app/v1/hello`); a newer host installer (from the bot or our GitHub releases, SHA-256
   checked) installs silently; a newer package is fetched and loaded (a restart when one is already loaded). "Check now" on the Status page asks at once.
6. Uninstall: Windows Settings > Apps > VRCN. Data: `%APPDATA%\VRCN` (`device.json`, `settings.json`, `vrcn.sqlite3` personal, `neglect.sqlite3` Neglect,
   `logs\vrcn.log`, `cache\`), program + package: `%LOCALAPPDATA%\VRCN` (`pkg\<version>\`, `pkg\current.json`, `updates\`). `VRCN.exe wipe` removes stage 2 by hand.

Your own VRChat account: log in under **Settings > Accounts** (Log in to VRChat, Add another account, Switch, Log out) or by clicking the profile head at the
top of the sidebar ("Click to log in" while nobody is logged in). Settings open inside the main window (Esc or "Back to VRCN" closes them).

VRCN talks to VRChat as a third-party client (like VRCX): REST + pipeline with its own User-Agent, low rates, no automation of the personal account.
The risk is carried by the account that is logged in.

## For the DEV owner (release and updates)
The host lives in the **public** repository `ztvx/NeglectBlackBox` (`client/vrcn`, copied 1:1 from the private `NeglectBot` repository by
`python scripts/vrcn_sync_public.py <checkout>`; the bot repository is the master). Nothing in it needs a secret.
1. Raise `HOST_VERSION` in `vrcn_host/version.py` (`PKG_PUBKEY` already holds the base64 Ed25519 verify key of the private secret
   `VRCN_PKG_SIGNING_KEY`; an empty value would accept no package; never put the seed there), push the bot repository, run the sync script
   (`python scripts/vrcn_sync_public.py <checkout of ztvx/NeglectBlackBox>`, `--dry-run` first) and commit + push in that checkout to `main` of the public
   repository. The workflow `VRCN host (Windows)` (`.github/workflows/vrcn.yml`, public repo only) runs `main.py selftest`, builds `dist\VRCN\` (PyInstaller, `vrcn.spec`), runs `VRCN.exe selftest`
   on the exe, builds `VRCN-Setup.exe` (`installer.iss`), writes `SHA256SUMS.txt` and makes the release `vrcn-v<version>`.
2. The bot picks the release up (`app_package.host_sync_github`, tag `vrcn-v`) and offers it to every VRCN through `hello.latest_host`; with the DEV switch
   `reader_bridge` the old readers get it as their update too (`hello.latest = {HOST_VERSION, "bot", sha}`, `release_file()` serves `VRCN-Setup-<v>.exe`).
3. The stage 2 package: raise `PKG_VERSION` in `client/vrcn_pkg/vrcn_pkg/__init__.py` (and `MIN_HOST` only when it needs a newer host) and push to `main` of the
   private repository. The workflow `vrcn-package.yml` (also `gh workflow run vrcn-package.yml`) packs + signs it (`scripts/vrcn_pack.py`), checks it with
   `VRCN.exe pkg-selftest <zip>` inside the newest public host and uploads it to the bot (`/app/v1/package-upload`, `BB_RELEASE_TOKEN`). Local test zip:
   `python -I scripts/vrcn_pack.py --unsigned --out <dir>`, then `VRCN.exe pkg-selftest <zip> --unsigned` (skips the signature check; the workflow never does). A package that imports a module the host does not bundle fails
   the pkg-selftest: add the module to `HOST_HIDDEN_IMPORTS` in `vrcn.spec` and release a new host first.
4. Installer switches (Inno): `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`; a silent install starts VRCN afterwards, `/NOSTART=1` does not (used by the build
   self-test on a GitHub runner so that the runner never registers as a device). The installer is per user and takes no `{userprofile}` constant (it reads
   `USERPROFILE` with `GetEnv`).
5. Hosts install only a version newer than theirs, only from the bot (signed request) or `github.com/ztvx/NeglectBlackBox/releases/download/` (the old
   SparkTobiachii folders stay accepted), and only when the SHA-256 matches.

## Themes
- Discord-like look, dark and light. Built-in base themes: Midnight (default), Daylight, Noir, AMOLED; presets with overrides in
  `vrcn_host/assets/themes/*.vrcntheme` (Ocean, Forest, Rose, Mocha, ...). Settings -> General: Mode (Dark / Light / Like Windows) and Theme; the
  Appearance page (Neglect package) changes every colour, font, radius, density, the wallpaper and custom QSS live.
- Own themes: a `.vrcntheme` JSON file (`{"format": "vrcntheme", "name": "...", "author": "...", "base": "midnight", "overrides": {"accent": "#2bb3c0"},
  "custom_qss": ""}`) in `%APPDATA%\VRCN\themes\`; it appears in the Theme list. Token names: `vrcn_host/theme/themes.py` (`KEYS`); the custom QSS
  may use `{token}` placeholders. Export / import from the Appearance page.
- For developers: `Theme.apply(app, bus)` sets palette + stylesheet and emits `Bus.theme_changed`; widgets never hold literal colours
  (`tests/vrcn/test_no_hardcoded_colours.py`). Screenshots of every page in dark and light: `python -m tests.vrcn.screenshots <out_dir>`.

## Developing
- `python -m vrcn_host.main run | show | selftest | pkg-selftest <zip> [--unsigned] | wipe [--no-pkg]` from `client/vrcn` (needs `requirements-client.txt`; Linux:
  `QT_QPA_PLATFORM=offscreen` for the headless modes). `selftest` writes `selftest.txt` into the data folder and exits 0 without a network.
- Modules: `paths` (folders, reader migration), `identity` (device key, DPAPI), `botclient` (signed aiohttp), `updater`, `package` (verify / install /
  rollback / wipe / load / ensure), `worker` (asyncio QThread + `call_ui`), `settings`, `db`, `theme` (theme engine: `themes.py` base themes, `base.qss`, `.vrcntheme` presets, tinted icons), `ui/` (frame, widgets,
  shell, statusbar, status_page), `tray`, `hotkey`, `single`, `vrchat`, `main`. The contract with the package: `contracts.py` (frozen, `CONTRACTS_VERSION`).
- Tests: `tests/vrcn/test_host_*.py` (Linux, offscreen); quality gate `python scripts/check.py --client`. The Windows parts (DPAPI, mutex + event,
  RegisterHotKey, tray, frameless window on a real desktop, installer migration) can only be tried on Windows.

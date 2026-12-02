# Nebula host (Windows)

**Nebula is the new name of VRCN (host 2.0.0).** The Python packages keep their old names (`vrcn_host`, `vrcn_pkg`), like the folder `client/vrcn`,
the right `dept_vrcn` and the package files `.vrcnpkg`.

The Neglect companion program for VRChat, stage 1: a native window (Python 3.13 + PySide6, PyInstaller onedir, Inno Setup) that holds the device key,
the Discord link, the updater and the loader of the signed Neglect package (stage 2). **No Neglect logic and no Neglect data live in this folder.**
The successor of the Black Box reader (`client/blackbox_reader`): same device key, same approval.

## For staff (install and use)
1. Get `Nebula-Setup.exe` (GitHub release `nebula-v<version>` of `ztvx/NeglectBlackBox`, or the Black Box reader updates itself to it when the DEV owner
   switches the reader bridge on; an installed VRCN updates itself to Nebula). It installs per user into `%LOCALAPPDATA%\Nebula`, starts with Windows and
   sits in the tray. An installed VRCN or Black Box reader is replaced by the installer; its approval is taken over (on the first start Nebula copies
   `%APPDATA%\VRCN` - kept as a backup - or `device.json` from `%APPDATA%\NeglectBlackBox`).
2. On the first start your browser opens once: **log in with Discord**. That proves who sits at this PC. The DEV owner approves the PC in the dashboard
   (Black Box > Devices). Until then the window shows the Status page only.
3. After the approval (and the right `dept_vrcn`) the program fetches the signed Neglect package from the bot, checks it (SHA-256, Ed25519 signature,
   file list, contract version) and loads it: the navigation fills with Personal / Neglect / Tools. When the approval is withdrawn or you leave the staff
   team, the package, the Neglect database and the caches are deleted from the PC at the next check-in and the program restarts in stage 1.
4. **Ctrl+Shift+N** shows / hides the window (setting `host.hotkey` in `%APPDATA%\Nebula\settings.json`, taken over from VRCN / the reader). The X and Esc hide it
   to the tray; **Quit Nebula** is in the tray menu. The status bar has five lamps: VRChat running, VRChat API, pipeline socket, bot, recorder.
5. The program updates itself: every 5 minutes it asks the bot (`/app/v1/hello`); a newer host installer (from the bot or our GitHub releases, SHA-256
   checked) installs silently; a newer package is fetched and loaded (a restart when one is already loaded). "Check now" on the Status page asks at once.
6. Uninstall: Windows Settings > Apps > Nebula. Data: `%APPDATA%\Nebula` (`device.json`, `settings.json`, `vrcn.sqlite3` personal, `neglect.sqlite3` Neglect,
   `logs\nebula.log`, `cache\`), program + package: `%LOCALAPPDATA%\Nebula` (`pkg\<version>\`, `pkg\current.json`, `updates\`). `Nebula.exe wipe` removes stage 2 by hand.
   After the upgrade from VRCN the old `%APPDATA%\VRCN` stays as a backup (note `MOVED_TO_NEBULA.txt`); it can be deleted once Nebula runs fine.

Your own VRChat account: log in under **Settings > Accounts** (Log in to VRChat, Add another account, Switch, Log out) or by clicking the profile head at the
top of the sidebar ("Click to log in" while nobody is logged in). Settings open inside the main window (Esc or "Back to Nebula" closes them).

Nebula talks to VRChat as a third-party client (like VRCX): REST + pipeline with its own User-Agent, low rates, no automation of the personal account.
The risk is carried by the account that is logged in.

## For the DEV owner (release and updates)
The host lives in the **public** repository `ztvx/NeglectBlackBox` (`client/vrcn`, copied 1:1 from the private `NeglectBot` repository by
`python scripts/vrcn_sync_public.py <checkout>`; the bot repository is the master). Nothing in it needs a secret.
1. Raise `HOST_VERSION` in `vrcn_host/version.py` (`PKG_PUBKEY` already holds the base64 Ed25519 verify key of the private secret
   `VRCN_PKG_SIGNING_KEY`; an empty value would accept no package; never put the seed there), push the bot repository, run the sync script
   (`python scripts/vrcn_sync_public.py <checkout of ztvx/NeglectBlackBox>`, `--dry-run` first) and commit + push in that checkout to `main` of the public
   repository. The workflow `Nebula host (Windows)` (`.github/workflows/vrcn.yml`, public repo only) runs `main.py selftest`, builds `dist\Nebula\` (PyInstaller, `vrcn.spec`), runs `Nebula.exe selftest`
   on the exe, builds `Nebula-Setup.exe` (`installer.iss`), writes `SHA256SUMS.txt` and makes the release `nebula-v<version>` (`vrcn-v<version>` up to 1.3.4).
2. The bot picks the release up (`app_package.host_sync_github`, tags `nebula-v` and `vrcn-v`, the highest version wins) and offers it to every host through `hello.latest_host`; with the DEV switch
   `reader_bridge` the old readers get it as their update too (`hello.latest = {HOST_VERSION, "bot", sha}`, `release_file()` serves `Nebula-Setup-<v>.exe`).
3. The stage 2 package: raise `PKG_VERSION` in `client/vrcn_pkg/vrcn_pkg/__init__.py` (and `MIN_HOST` only when it needs a newer host) and push to `main` of the
   private repository. The workflow `vrcn-package.yml` (also `gh workflow run vrcn-package.yml`) packs + signs it (`scripts/vrcn_pack.py`), checks it with
   `Nebula.exe pkg-selftest <zip>` inside the newest public host and uploads it to the bot (`/app/v1/package-upload`, `BB_RELEASE_TOKEN`). Local test zip:
   `python -I scripts/vrcn_pack.py --unsigned --out <dir>`, then `Nebula.exe pkg-selftest <zip> --unsigned` (skips the signature check; the workflow never does). A package that imports a module the host does not bundle fails
   the pkg-selftest: add the module to `HOST_HIDDEN_IMPORTS` in `vrcn.spec` and release a new host first.
4. Installer switches (Inno): `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`; a silent install starts Nebula afterwards, `/NOSTART=1` does not (used by the build
   self-test on a GitHub runner so that the runner never registers as a device). The installer is per user and takes no `{userprofile}` constant (it reads
   `USERPROFILE` with `GetEnv`).
5. Hosts install only a version newer than theirs, only from the bot (signed request) or `github.com/ztvx/NeglectBlackBox/releases/download/` (the old
   SparkTobiachii folders stay accepted), and only when the SHA-256 matches.

## Themes
- Discord-like look, dark and light. Built-in base themes: Midnight (default), Daylight, Noir, AMOLED; presets with overrides in
  `vrcn_host/assets/themes/*.vrcntheme` (Ocean, Forest, Rose, Mocha, ...). Settings -> General: Mode (Dark / Light / Like Windows) and Theme; the
  Appearance page (Neglect package) changes every colour, font, radius, density, the wallpaper and custom QSS live.
- Own themes: a `.vrcntheme` JSON file (`{"format": "vrcntheme", "name": "...", "author": "...", "base": "midnight", "overrides": {"accent": "#2bb3c0"},
  "custom_qss": ""}`) in `%APPDATA%\Nebula\themes\`; it appears in the Theme list. Token names: `vrcn_host/theme/themes.py` (`KEYS`); the custom QSS
  may use `{token}` placeholders. Export / import from the Appearance page.
- For developers: `Theme.apply(app, bus)` sets palette + stylesheet and emits `Bus.theme_changed`; widgets never hold literal colours
  (`tests/vrcn/test_no_hardcoded_colours.py`). Screenshots of every page in dark and light: `python -m tests.vrcn.screenshots <out_dir>`.

## Developing
- `python -m vrcn_host.main run | show | selftest | pkg-selftest <zip> [--unsigned] | wipe [--no-pkg]` from `client/vrcn` (needs `requirements-client.txt`; Linux:
  `QT_QPA_PLATFORM=offscreen` for the headless modes). `selftest` writes `selftest.txt` into the data folder and exits 0 without a network.
- Modules: `paths` (folders, VRCN + reader migration), `identity` (device key, DPAPI), `botclient` (signed aiohttp), `updater`, `package` (verify / install /
  rollback / wipe / load / ensure), `worker` (asyncio QThread + `call_ui`), `settings`, `db`, `theme` (theme engine: `themes.py` base themes, `base.qss`, `.vrcntheme` presets, tinted icons), `ui/` (frame, widgets,
  shell, statusbar, status_page), `tray`, `hotkey`, `single`, `vrchat`, `main`. The contract with the package: `contracts.py` (frozen, `CONTRACTS_VERSION`).
- Tests: `tests/vrcn/test_host_*.py` (Linux, offscreen); quality gate `python scripts/check.py --client`. The Windows parts (DPAPI, mutex + event,
  RegisterHotKey, tray, frameless window on a real desktop, installer migration VRCN -> Nebula) can only be tried on Windows.

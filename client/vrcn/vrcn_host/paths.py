"""vrcn_host.paths - where Nebula (named VRCN until host 2.0.0) keeps its files, and the take-over of the older installations' data.

  %APPDATA%\\Nebula      data: device.json (the device key: same device_id = the PC stays approved), settings.json, vrcn.sqlite3 (personal + the
                        account vault, stays), neglect.sqlite3 (Neglect data, wiped with the package), themes\\, registry\\, logs\\nebula.log, cache\\
  %LOCALAPPDATA%\\Nebula program: the onedir exe Nebula.exe (installer), pkg\\<version>\\ + pkg\\current.json (stage 2), updates\\ (downloaded installers)

Without the Windows variables (development on Linux) the folders are ~/.config/Nebula and ~/.local/share/Nebula, like `reader.data_dir`.
Take-overs on the first start (main.run, in this order; each only while Nebula has no device.json of its own):
  `migrate_from_vrcn()`      host 2.0.0: COPIES the whole data folder of VRCN (%APPDATA%\\VRCN, host <= 1.3.4) - device.json last, as the commit mark -
                             and leaves the old folder as a backup. The package is NOT copied: the host fetches it again from the bot (signed, verified).
  `migrate_from_blackbox()`  copies device.json and the four settings of the Black Box reader (paused / hotkey / avatar_ids / scavenge) ONCE.
`cleanup_old_program()` removes what the installer could not delete of %LOCALAPPDATA%\\VRCN (the running old installer, updates\\VRCN-Setup.exe)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("vrcn.paths")

APP_NAME = "Nebula"
OLD_APP_NAME = "VRCN"  # the name up to host 1.3.4: data in %APPDATA%\\VRCN, program in %LOCALAPPDATA%\\VRCN
OLD_EXE = "VRCN.exe"
BLACKBOX_NAME = "NeglectBlackBox"
# reader settings.json key -> Nebula dotted key (the hotkey shows / hides the host window, so it is a host setting; the rest belongs to the recorder package)
BLACKBOX_SETTINGS: dict[str, str] = {"paused": "recorder.paused", "avatar_ids": "recorder.avatar_ids", "scavenge": "recorder.scavenge", "hotkey": "host.hotkey"}


def _appdata_root() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / ".config")


def _localdata_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")


def vrchat_log_dir() -> Path:
    """`%LOCALAPPDATA%Low\\VRChat\\VRChat` (= %LOCALAPPDATA%\\..\\LocalLow); elsewhere a development folder."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local).parent / "LocalLow" / "VRChat" / "VRChat"
    return Path.home() / ".config" / "VRChat"


def vrchat_pictures_dir() -> Path:
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    for cand in (home / "OneDrive" / "Pictures" / "VRChat", home / "Pictures" / "VRChat"):
        if cand.exists():
            return cand
    return home / "Pictures" / "VRChat"


def blackbox_dir() -> Path:
    """The data folder of the Black Box reader (`%APPDATA%\\NeglectBlackBox`)."""
    return _appdata_root() / BLACKBOX_NAME


def vrcn_dir() -> Path:
    """The data folder of VRCN, the name of this program up to host 1.3.4 (`%APPDATA%\\VRCN`)."""
    return _appdata_root() / OLD_APP_NAME


def vrcn_program_dir() -> Path:
    """The program folder of VRCN up to host 1.3.4 (`%LOCALAPPDATA%\\VRCN`: VRCN.exe, pkg\\, updates\\)."""
    return _localdata_root() / OLD_APP_NAME


@dataclass
class VrcnPaths:
    """The `Paths` protocol of the contract. `ensure()` creates the folders."""

    appdata: Path
    localdata: Path
    vrchat_log_dir: Path = field(default_factory=vrchat_log_dir)
    vrchat_pictures: Path = field(default_factory=vrchat_pictures_dir)

    @property
    def device_file(self) -> Path:
        return self.appdata / "device.json"

    @property
    def settings_file(self) -> Path:
        return self.appdata / "settings.json"

    @property
    def personal_db(self) -> Path:
        return self.appdata / "vrcn.sqlite3"

    @property
    def neglect_db(self) -> Path:
        return self.appdata / "neglect.sqlite3"

    @property
    def logs(self) -> Path:
        return self.appdata / "logs"

    @property
    def cache(self) -> Path:
        return self.appdata / "cache"

    @property
    def pkg_dir(self) -> Path:
        return self.localdata / "pkg"

    @property
    def updates(self) -> Path:
        return self.localdata / "updates"

    @property
    def log_file(self) -> Path:
        return self.logs / "nebula.log"

    def ensure(self) -> VrcnPaths:
        for p in (self.appdata, self.localdata, self.logs, self.cache, self.pkg_dir, self.updates):
            p.mkdir(parents=True, exist_ok=True)
        return self


def default_paths() -> VrcnPaths:
    return VrcnPaths(_appdata_root() / APP_NAME, _localdata_root() / APP_NAME)


def temp_paths(root: Path) -> VrcnPaths:
    """Every folder under `root` (tests, selftest): nothing of the real installation is touched."""
    return VrcnPaths(root / "appdata", root / "localdata", root / "VRChat", root / "Pictures" / "VRChat").ensure()


def migrate_from_blackbox(paths: VrcnPaths, source: Path | None = None) -> list[str]:
    """Take over device.json (same device_id -> the PC stays approved) and the reader's settings from `%APPDATA%\\NeglectBlackBox`, each only when Nebula has
    none of its own yet. Returns what was copied (`["device.json", "settings:paused", ...]`); the reader's files stay untouched."""
    src = source if source is not None else blackbox_dir()
    done: list[str] = []
    if not src.is_dir():
        return done
    paths.appdata.mkdir(parents=True, exist_ok=True)
    old_device = src / "device.json"
    if old_device.is_file() and not paths.device_file.exists():
        try:
            cfg = json.loads(old_device.read_text("utf-8"))
            if cfg.get("key") and cfg.get("device_id"):
                shutil.copyfile(old_device, paths.device_file)
                try:
                    paths.device_file.chmod(0o600)
                except OSError:
                    pass
                done.append("device.json")
        except (OSError, ValueError):
            log.warning("the reader's device.json could not be read", exc_info=True)
    old_settings = src / "settings.json"
    if old_settings.is_file() and not paths.settings_file.exists():
        try:
            old = json.loads(old_settings.read_text("utf-8"))
        except (OSError, ValueError):
            old = {}
        new = {BLACKBOX_SETTINGS[k]: old[k] for k in BLACKBOX_SETTINGS if k in old}
        if new:
            paths.settings_file.write_text(json.dumps(new, indent=2, sort_keys=True), "utf-8")
            done.extend(f"settings:{k}" for k in BLACKBOX_SETTINGS if k in old)
    if done:
        log.info("taken over from the Black Box reader: %s", ", ".join(done))
    return done


# ---------------------------------------------------------------- host 2.0.0: VRCN -> Nebula
# never copied: the old run's log / crash files, the Linux single-instance lock and show flag (logs\ stays in the old folder, the backup)
VRCN_SKIP = frozenset({"logs", "crash.txt", "selftest.txt", "vrcn.lock", "show.flag"})
VRCN_NOTE = "MOVED_TO_NEBULA.txt"


def _valid_device(path: Path) -> bool:
    try:
        cfg = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(cfg, dict) and bool(cfg.get("key")) and bool(cfg.get("device_id"))


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def migrate_from_vrcn(paths: VrcnPaths, source: Path | None = None) -> list[str]:
    """Copy the data folder of VRCN (`%APPDATA%\\VRCN`) into Nebula's once: only when Nebula has no device.json yet and VRCN has a valid one.

    Everything is COPIED (settings, both databases with their -wal / -shm files, the account vault inside vrcn.sqlite3, themes, registry backups,
    cache), never moved: the old folder stays as a backup and gets a note. A file Nebula already has is never overwritten. device.json (DPAPI-sealed
    per Windows user - the same user, so it still opens) is copied LAST: it is the mark that the copy is complete, so a copy that was cut off is simply
    finished at the next start. Same device key + device_id = the PC stays approved. Returns the copied paths (relative, posix)."""
    src = source if source is not None else vrcn_dir()
    done: list[str] = []
    if paths.device_file.exists() or not src.is_dir() or _same(src, paths.appdata):
        return done
    old_device = src / "device.json"
    if not (old_device.is_file() and _valid_device(old_device)):
        return done
    paths.appdata.mkdir(parents=True, exist_ok=True)
    try:
        for item in sorted(src.rglob("*")):
            rel = item.relative_to(src)
            if rel.parts[0] in VRCN_SKIP or rel == Path("device.json") or rel.name == VRCN_NOTE or not item.is_file():
                continue
            dest = paths.appdata / rel
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            done.append(rel.as_posix())
        shutil.copy2(old_device, paths.device_file)
        try:
            paths.device_file.chmod(0o600)
        except OSError:
            pass
        done.append("device.json")
    except OSError:
        log.warning("copying the VRCN data folder %s stopped (finished at the next start)", src, exc_info=True)
        return done
    try:
        (src / VRCN_NOTE).write_text(f"Nebula (the new name of VRCN) copied this folder to {paths.appdata} on {time.strftime('%Y-%m-%d %H:%M')}.\n"
                                     "This folder is only a backup now; it can be deleted once Nebula runs fine.\n", "utf-8")
    except OSError:
        pass
    log.info("taken over from VRCN (%s): %d files - %s", src, len(done), ", ".join(done[:20]) + (" ..." if len(done) > 20 else ""))
    return done


def cleanup_old_program(paths: VrcnPaths, old: Path | None = None) -> bool:
    """Remove the leftovers of VRCN's program folder (`%LOCALAPPDATA%\\VRCN`). The Nebula installer deletes it, except the file it was started from
    (updates\\VRCN-Setup.exe, held open while it runs). Only when VRCN.exe is gone (= VRCN is no longer installed there); never Nebula's own folder.
    True when the folder is gone. Without `old` only on Windows (a Linux development folder is never touched)."""
    if old is None:
        if sys.platform != "win32":
            return False
        old = vrcn_program_dir()
    if not old.is_dir() or _same(old, paths.localdata) or (old / OLD_EXE).exists():
        return False
    shutil.rmtree(old, ignore_errors=True)
    if old.exists():
        log.info("the old VRCN program folder %s could not be removed completely (retried at the next start)", old)
        return False
    log.info("removed the old VRCN program folder %s", old)
    return True


__all__ = ["APP_NAME", "BLACKBOX_NAME", "BLACKBOX_SETTINGS", "OLD_APP_NAME", "OLD_EXE", "VRCN_NOTE", "VRCN_SKIP", "VrcnPaths", "blackbox_dir", "cleanup_old_program",
           "default_paths", "migrate_from_blackbox", "migrate_from_vrcn", "temp_paths", "vrchat_log_dir", "vrchat_pictures_dir", "vrcn_dir", "vrcn_program_dir"]

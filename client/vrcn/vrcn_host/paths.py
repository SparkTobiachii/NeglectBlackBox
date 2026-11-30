"""vrcn_host.paths - where VRCN keeps its files, and the take-over of the Black Box reader's identity.

  %APPDATA%\\VRCN        data: device.json (the device key, taken over from %APPDATA%\\NeglectBlackBox so the device_id stays the same and the PC stays
                        approved), settings.json, vrcn.sqlite3 (personal, stays), neglect.sqlite3 (Neglect data, wiped with the package), logs\\, cache\\
  %LOCALAPPDATA%\\VRCN   program: the onedir exe (installer), pkg\\<version>\\ + pkg\\current.json (stage 2), updates\\ (downloaded installers)

Without the Windows variables (development on Linux) the folders are ~/.config/VRCN and ~/.local/share/VRCN, like `reader.data_dir`.
`migrate_from_blackbox()` copies device.json and the four settings of the reader (paused / hotkey / avatar_ids / scavenge) ONCE, when VRCN has none yet."""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("vrcn.paths")

APP_NAME = "VRCN"
BLACKBOX_NAME = "NeglectBlackBox"
# reader settings.json key -> VRCN dotted key (the hotkey shows / hides the host window, so it is a host setting; the rest belongs to the recorder package)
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
        return self.logs / "vrcn.log"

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
    """Take over device.json (same device_id -> the PC stays approved) and the reader's settings from `%APPDATA%\\NeglectBlackBox`, each only when VRCN has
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


__all__ = ["APP_NAME", "BLACKBOX_NAME", "BLACKBOX_SETTINGS", "VrcnPaths", "blackbox_dir", "default_paths", "migrate_from_blackbox", "temp_paths", "vrchat_log_dir", "vrchat_pictures_dir"]

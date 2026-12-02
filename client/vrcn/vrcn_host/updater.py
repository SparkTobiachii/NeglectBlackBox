"""vrcn_host.updater - the host updates itself (port of reader.update_wanted / download_update / apply_update / fresh_env).

`hello` answers `latest_host = {version, sha256, url}`. An installer is taken only when the version is newer, the SHA-256 is announced and matches,
and the source is the bot itself (`url == "bot"`: signed `GET /bb/v1/update/<version>`, the same route the reader uses) or one of our own GitHub
release folders. The installer runs with `/VERYSILENT` and replaces the program; the process ends when the installer starts."""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path

import aiohttp

from vrcn_host.contracts import BotClient
from vrcn_host.version import HOST_VERSION

log = logging.getLogger("vrcn.update")

UPDATE_PREFIXES = (
    "https://github.com/ztvx/NeglectBlackBox/releases/download/",
    "https://github.com/SparkTobiachii/NeglectBlackBox/releases/download/",
    "https://github.com/SparkTobiachii/NeglectBotDashboard/releases/download/",
)
UPDATE_FROM_BOT = "bot"
INSTALLER_NAME = "Nebula-Setup.exe"  # the local file name only (hosts <= 1.3.4 save VRCN-Setup.exe); the bot / GitHub name does not matter
INSTALLER_MAX = 200 * 1024 * 1024
INSTALLER_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")


def version_tuple(v: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def is_version(v: object) -> bool:
    s = str(v or "")
    return bool(s) and all(c in "0123456789." for c in s) and not s.startswith(".") and not s.endswith(".") and ".." not in s


def is_sha256(s: object) -> bool:
    t = str(s or "").lower()
    return len(t) == 64 and all(c in "0123456789abcdef" for c in t)


def update_wanted(latest: dict | None, current: str = HOST_VERSION) -> bool:
    """Newer than `current`, from the bot or our GitHub releases, with a SHA-256 to check against."""
    if not latest:
        return False
    url, version = str(latest.get("url", "")), str(latest.get("version", ""))
    source_ok = url.startswith(UPDATE_PREFIXES) or (url == UPDATE_FROM_BOT and is_version(version))
    return is_version(version) and version_tuple(version) > version_tuple(current) and source_ok and is_sha256(latest.get("sha256"))


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


async def fetch_url(url: str, target: Path, limit: int = INSTALLER_MAX) -> bool:
    """GET a GitHub release file to `target`. False when the final address is not https or the file is too big (tests replace this function)."""
    from vrcn_host.botclient import USER_AGENT, tls_context

    async with (aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=tls_context()), headers={"User-Agent": USER_AGENT}) as session,
                session.get(url, timeout=aiohttp.ClientTimeout(total=600, sock_read=60)) as resp):
        if resp.status != 200 or not str(resp.url).startswith("https://"):
            return False
        size = 0
        with open(target, "wb") as out:  # noqa: ASYNC230 - chunks are small, the file is local
            async for chunk in resp.content.iter_chunked(1 << 20):
                size += len(chunk)
                if size > limit:
                    return False
                out.write(chunk)
    return True


def discard(path: Path) -> bool:
    """Delete a file, never raise: on Windows the installer of an earlier try can still hold it (WinError 32 in the owner's log, host 1.3.0 - the
    error ended the hello loop's round). True when it is gone."""
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError as e:
        log.info("could not remove %s: %s", path.name, e)
        return not path.exists()


def free_target(updates_dir: Path, version: str = "") -> Path:
    """Where the installer is downloaded: `Nebula-Setup.exe`, or - when that file is still in use and cannot be replaced - `Nebula-Setup-<version>-<n>.exe`
    (host 1.3.1)."""
    updates_dir.mkdir(parents=True, exist_ok=True)
    target = updates_dir / INSTALLER_NAME
    if discard(target):
        return target
    stem = "Nebula-Setup-" + "".join(c for c in version if c.isalnum() or c in ".-")
    for n in range(1, 50):
        cand = updates_dir / f"{stem}-{n}.exe"
        if discard(cand):
            return cand
    return updates_dir / f"{stem}-{os.getpid()}.exe"


async def download_update(latest: dict, updates_dir: Path, bot: BotClient | None = None) -> Path | None:
    """Fetch the installer and check its SHA-256 against the one the bot announced. Returns the file only when it matches; otherwise nothing is kept."""
    if not update_wanted(latest, "0.0.0"):
        return None
    target = free_target(Path(updates_dir), str(latest.get("version") or ""))
    try:
        if latest["url"] == UPDATE_FROM_BOT:
            if bot is None:
                return None
            await bot.download(f"/bb/v1/update/{latest['version']}", target)
        elif not await fetch_url(str(latest["url"]), target):
            discard(target)
            return None
    except Exception as e:
        log.info("update download failed: %s", e)
        discard(target)
        return None
    if not target.exists() or file_sha256(target) != str(latest["sha256"]).lower():
        discard(target)
        log.warning("update refused: SHA-256 does not match")
        return None
    return target


def fresh_env() -> dict[str, str]:
    """The environment for the installer, which starts the NEW exe: a PyInstaller exe that inherits `_MEIPASS2` / `_PYI_*` would reuse this program's temp
    folder (gone when this process ends) and fail with "Failed to load Python DLL"."""
    env = {k: v for k, v in os.environ.items() if not (k.startswith("_MEI") or k.startswith("_PYI") or k == "_MEIPASS2")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def start_installer(installer: Path) -> None:
    """Start the silent installer detached from this process (it replaces the program and starts the new one)."""
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(installer), *INSTALLER_ARGS], creationflags=flags, env=fresh_env(), close_fds=True)


async def apply_update(latest: dict, updates_dir: Path, bot: BotClient | None = None, exit_fn=os._exit) -> bool:
    """Download, check and start the installer. Ends the process (`exit_fn(0)`) once the installer runs; False when nothing was started."""
    installer = await download_update(latest, updates_dir, bot)
    if installer is None:
        return False
    log.info("starting the installer of version %s", latest.get("version"))
    try:
        start_installer(installer)
    except OSError as e:
        log.warning("the installer could not be started: %s", e)
        return False
    exit_fn(0)
    return True


__all__ = ["INSTALLER_ARGS", "INSTALLER_MAX", "INSTALLER_NAME", "UPDATE_FROM_BOT", "UPDATE_PREFIXES", "apply_update", "discard", "download_update", "fetch_url", "file_sha256", "free_target",
           "fresh_env", "is_sha256", "is_version", "start_installer", "update_wanted", "version_tuple"]

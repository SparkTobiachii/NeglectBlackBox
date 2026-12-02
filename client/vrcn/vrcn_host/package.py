"""vrcn_host.package - the stage 2 store: verify, install, roll back, wipe and load the signed Neglect package `vrcn_pkg`.

A package is `neglect_pkg-<version>.vrcnpkg`, a zip with
  manifest.json   {"version", "min_host", "contracts", "files": {"vrcn_pkg/...": sha256}}
  manifest.sig    base64 Ed25519 signature of the exact manifest.json bytes, made with the seed `VRCN_PKG_SIGNING_KEY` (scripts/vrcn_pack.py)
  vrcn_pkg/**     only .py / .qss / .svg / .json / .png, no `..`, no absolute paths, no backslashes

`verify()` refuses anything else: wrong file SHA-256 (hello announced it), a bad or missing signature (`version.PKG_PUBKEY`, empty = stage 1 only), a file
outside the whitelist, a file whose SHA-256 differs from the manifest, a `min_host` above this host, a `contracts` other than the host's.
`install()` unpacks to `pkg/<version>/`, writes `pkg/current.json` {"version", "previous"} and keeps ONE previous version for `rollback()`.
`load()` imports `vrcn_pkg` from `pkg/<current>/` and calls `register_all(ctx)`; a failure rolls back and raises. `wipe()` removes the package folder,
the Neglect database and the caches (revoke, rank loss, `package: null`). `ensure()` orchestrates download + verify + install for a hello answer."""

from __future__ import annotations

import base64
import importlib
import json
import logging
import os
import shutil
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from vrcn_host import version as hv
from vrcn_host.updater import file_sha256, is_sha256, is_version, version_tuple

log = logging.getLogger("vrcn.package")

MANIFEST, SIGNATURE, ROOT = "manifest.json", "manifest.sig", "vrcn_pkg"
ENTRY_SUFFIXES = (".py", ".qss", ".svg", ".json", ".png")
CURRENT = "current.json"
PKG_MIN, PKG_MAX = 1024, 40 * 1024 * 1024
STATES = ("none", "downloading", "verifying", "installing", "loaded", "wiped", "error")


class PackageError(Exception):
    """The package was refused or could not be used; `str(e)` says why (shown on the status page, sent as `pkg_error` with the next hello)."""


@dataclass
class Manifest:
    version: str
    min_host: str
    contracts: int
    files: dict[str, str]
    raw: bytes = b""
    sha256: str = ""  # of the zip file
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- checks
def safe_entry(name: str) -> bool:
    """A zip entry the package may contain: a relative posix path under vrcn_pkg/ with a whitelisted suffix (or a folder), or the two manifest files."""
    if name in (MANIFEST, SIGNATURE):
        return True
    if not name or "\\" in name or name.startswith("/") or "\x00" in name:
        return False
    parts = PurePosixPath(name).parts
    if not parts or parts[0] != ROOT or any(p in ("..", ".", "") for p in parts):
        return False
    if name.endswith("/"):
        return True
    return PurePosixPath(name).suffix.lower() in ENTRY_SUFFIXES


def parse_manifest(raw: bytes) -> Manifest:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise PackageError("manifest.json is not valid JSON") from e
    if not isinstance(data, dict):
        raise PackageError("manifest.json is not an object")
    version, min_host, files = data.get("version"), data.get("min_host"), data.get("files")
    if not is_version(version) or not is_version(min_host):
        raise PackageError("manifest: version / min_host missing or not a version")
    try:
        contracts = int(data.get("contracts") or "x")
    except (TypeError, ValueError) as e:
        raise PackageError("manifest: contracts missing") from e
    if not isinstance(files, dict) or not files or not all(isinstance(k, str) and is_sha256(v) for k, v in files.items()):
        raise PackageError("manifest: files must map paths to sha256 values")
    extra = {k: v for k, v in data.items() if k not in ("version", "min_host", "contracts", "files")}
    return Manifest(str(version), str(min_host), contracts, {k: str(v).lower() for k, v in files.items()}, raw, extra=extra)


def verify_signature(raw: bytes, sig_b64: bytes | str, pubkey_b64: str) -> None:
    from nacl.exceptions import BadSignatureError
    from nacl.signing import VerifyKey

    try:
        key = VerifyKey(base64.b64decode(pubkey_b64))
        sig = base64.b64decode(sig_b64.strip() if isinstance(sig_b64, bytes) else sig_b64.strip().encode())
        key.verify(raw, sig)
    except (BadSignatureError, ValueError, TypeError) as e:
        raise PackageError("manifest signature does not verify") from e


def verify(zip_path: Path, expected_sha256: str | None, pubkey: str | None = None, host_version: str = hv.HOST_VERSION, contracts: int = hv.CONTRACTS_VERSION,
           require_signature: bool = True) -> Manifest:
    """Everything the host checks before a byte of the package is unpacked. `expected_sha256` is what hello announced (None = not checked: pkg-selftest
    of a local zip). `pubkey` defaults to `version.PKG_PUBKEY`; an empty key means "no package is accepted" unless `require_signature` is False
    (pkg-selftest without the release key)."""
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise PackageError("package file missing")
    size = zip_path.stat().st_size
    if size < PKG_MIN or size > PKG_MAX:
        raise PackageError(f"package size {size} out of range")
    digest = file_sha256(zip_path)
    if expected_sha256 is not None and digest != str(expected_sha256).lower():
        raise PackageError("package SHA-256 does not match the announced one")
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise PackageError("not a zip file") from e
    with zf:
        names = zf.namelist()
        bad = [n for n in names if not safe_entry(n)]
        if bad:
            raise PackageError(f"forbidden entry in the package: {bad[0]!r}")
        if MANIFEST not in names:
            raise PackageError("manifest.json missing")
        manifest = parse_manifest(zf.read(MANIFEST))
        manifest.sha256 = digest
        key = hv.PKG_PUBKEY if pubkey is None else pubkey
        if require_signature:  # False only for `pkg-selftest --unsigned` of a local zip: the signature is not looked at
            if not key:
                raise PackageError("this host has no package key: stage 1 only")
            if SIGNATURE not in names:
                raise PackageError("manifest.sig missing")
            verify_signature(manifest.raw, zf.read(SIGNATURE), key)
        if manifest.contracts != contracts:
            raise PackageError(f"package contract {manifest.contracts} differs from the host contract {contracts}")
        if version_tuple(manifest.min_host) > version_tuple(host_version):
            raise PackageError(f"package needs host {manifest.min_host}, this is {host_version}")
        payload = [n for n in names if n not in (MANIFEST, SIGNATURE) and not n.endswith("/")]
        if f"{ROOT}/__init__.py" not in payload:
            raise PackageError("vrcn_pkg/__init__.py missing")
        if set(payload) != set(manifest.files):
            missing = set(manifest.files) - set(payload)
            raise PackageError("manifest and zip disagree about the files" + (f" (missing {sorted(missing)[0]!r})" if missing else ""))
        for name in payload:
            info = zf.getinfo(name)
            if info.file_size > PKG_MAX:
                raise PackageError(f"{name} is too big")
            import hashlib

            h = hashlib.sha256()
            with zf.open(info) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != manifest.files[name]:
                raise PackageError(f"SHA-256 of {name} differs from the manifest")
    return manifest


# ---------------------------------------------------------------- the store (pkg/<version>/ + current.json)
def read_current(pkg_dir: Path) -> dict:
    try:
        data = json.loads((Path(pkg_dir) / CURRENT).read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_current(pkg_dir: Path, version: str, previous: str = "") -> None:
    Path(pkg_dir).mkdir(parents=True, exist_ok=True)
    tmp = Path(pkg_dir) / (CURRENT + ".tmp")
    tmp.write_text(json.dumps({"version": version, "previous": previous}), "utf-8")
    os.replace(tmp, Path(pkg_dir) / CURRENT)


def installed_version(pkg_dir: Path) -> str:
    """The version `load()` would import ("" when none is installed or its folder is gone)."""
    cur = read_current(pkg_dir)
    v = str(cur.get("version") or "")
    return v if v and (Path(pkg_dir) / v / ROOT / "__init__.py").is_file() else ""


def package_root(pkg_dir: Path, version: str) -> Path:
    return Path(pkg_dir) / version


def _exists(path) -> bool:
    return Path(path).exists()


def _rmtree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def install(zip_path: Path, pkg_dir: Path, manifest: Manifest) -> Path:
    """Unpack a VERIFIED package to pkg/<version>/ and make it current; the version that was current becomes `previous`, everything else is removed."""
    pkg_dir = Path(pkg_dir)
    pkg_dir.mkdir(parents=True, exist_ok=True)
    target = package_root(pkg_dir, manifest.version)
    staging = pkg_dir / (manifest.version + ".tmp")
    _rmtree(staging)
    staging.mkdir()
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if name in (MANIFEST, SIGNATURE) or name.endswith("/"):
                    continue
                if not safe_entry(name):  # verify() did this already; a second belt costs nothing
                    raise PackageError(f"forbidden entry {name!r}")
                dest = staging / PurePosixPath(name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            (staging / MANIFEST).write_bytes(manifest.raw)
    except Exception:
        _rmtree(staging)
        raise
    cur = read_current(pkg_dir)
    previous = str(cur.get("version") or "")
    if previous == manifest.version:
        previous = str(cur.get("previous") or "")
    _rmtree(target)
    os.replace(staging, target)
    write_current(pkg_dir, manifest.version, previous if previous and package_root(pkg_dir, previous).is_dir() else "")
    for child in pkg_dir.iterdir():
        if child.is_dir() and child.name not in (manifest.version, previous):
            _rmtree(child)
    log.info("package %s installed (previous %s)", manifest.version, previous or "-")
    return target


def rollback(pkg_dir: Path) -> str:
    """Make the previous version current and delete the broken one. Returns the version that is current now ("" when nothing is left)."""
    pkg_dir = Path(pkg_dir)
    cur = read_current(pkg_dir)
    broken, previous = str(cur.get("version") or ""), str(cur.get("previous") or "")
    if broken:
        _rmtree(package_root(pkg_dir, broken))
    if previous and package_root(pkg_dir, previous).is_dir():
        write_current(pkg_dir, previous, "")
        log.warning("package %s rolled back to %s", broken, previous)
        return previous
    (pkg_dir / CURRENT).unlink(missing_ok=True)
    log.warning("package %s removed, nothing to roll back to", broken)
    return ""


def wipe(paths) -> None:
    """Stage 2 leaves the PC: the package folder, the Neglect database (+ WAL files) and the caches. The personal database and the device key stay."""
    _rmtree(Path(paths.pkg_dir))
    Path(paths.pkg_dir).mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(paths.neglect_db) + suffix).unlink(missing_ok=True)
    cache = getattr(paths, "cache", None)
    if cache:
        _rmtree(Path(cache))
        Path(cache).mkdir(parents=True, exist_ok=True)
    log.info("stage 2 wiped")


# ---------------------------------------------------------------- loading
def forget_modules() -> None:
    """Drop every imported `vrcn_pkg*` module (a fresh import after an install in the same process; tests)."""
    for name in [m for m in sys.modules if m == ROOT or m.startswith(ROOT + ".")]:
        del sys.modules[name]


def load(ctx, pkg_dir: Path, version: str = "") -> list:
    """Import `vrcn_pkg` from pkg/<version>/ (default: current) and call `register_all(ctx)`. A failure (import, contract, register) rolls back to the
    previous version and raises PackageError; the caller decides whether to try the previous one. Returns the NavEntry list of `register_all`."""
    pkg_dir = Path(pkg_dir)
    version = version or installed_version(pkg_dir)
    if not version:
        raise PackageError("no package installed")
    root = package_root(pkg_dir, version)
    if not (root / ROOT / "__init__.py").is_file():
        raise PackageError(f"package folder {version} is incomplete")
    forget_modules()
    sys.path[:] = [p for p in sys.path if not Path(p).name.startswith(ROOT) and Path(p).parent != pkg_dir]
    sys.path.insert(0, str(root))
    try:
        pkg = importlib.import_module(ROOT)
        if str(getattr(pkg, "PKG_VERSION", "")) != version:
            raise PackageError(f"package says it is {getattr(pkg, 'PKG_VERSION', '?')}, the folder is {version}")
        checker = importlib.import_module(f"{ROOT}.contracts_check")
        checker.check(int(getattr(pkg, "CONTRACTS", getattr(checker, "CONTRACTS", hv.CONTRACTS_VERSION))))
        entries = list(pkg.register_all(ctx))
    except PackageError:
        rollback(pkg_dir)
        raise
    except Exception as e:
        log.error("package %s failed to load", version, exc_info=True)
        rollback(pkg_dir)
        raise PackageError(f"package {version} failed to load: {type(e).__name__}: {e}") from e
    ctx.pkg_version = version
    log.info("package %s loaded: %d nav entries", version, len(entries))
    return entries


# ---------------------------------------------------------------- ensure (download + verify + install for a hello answer)
def _emit(bus, state: str, text: str) -> None:
    if bus is not None:
        try:
            bus.package_state.emit(state, text)
        except Exception:
            log.debug("package_state not emitted", exc_info=True)


async def ensure(bot, paths, hello_package: dict | None, bus=None, pubkey: str | None = None) -> str:
    """Make the package `hello` announced the installed one. Returns the installed version ("" after a wipe when `hello_package` is None).
    Nothing happens when that version is already installed. Runs on the worker thread (download is async, the checks are quick file work)."""
    pkg_dir = Path(paths.pkg_dir)
    if not hello_package:
        if installed_version(pkg_dir) or _exists(paths.neglect_db):
            wipe(paths)
            _emit(bus, "wiped", "")
        return ""
    version, sha = str(hello_package.get("version") or ""), str(hello_package.get("sha256") or "").lower()
    if not is_version(version) or not is_sha256(sha):
        raise PackageError("hello announced a package without a version or SHA-256")
    if installed_version(pkg_dir) == version:
        return version
    if version_tuple(str(hello_package.get("min_host") or "0")) > version_tuple(hv.HOST_VERSION):
        raise PackageError(f"package {version} needs host {hello_package.get('min_host')}; update the host first")
    paths.updates.mkdir(parents=True, exist_ok=True)
    dest = Path(paths.updates) / f"neglect_pkg-{version}.vrcnpkg"
    _emit(bus, "downloading", version)
    try:
        await bot.download(f"/app/v1/package/{version}", dest)
        _emit(bus, "verifying", version)
        manifest = verify(dest, sha, pubkey)
        if manifest.version != version:
            raise PackageError(f"the package calls itself {manifest.version}, hello said {version}")
        _emit(bus, "installing", version)
        install(dest, pkg_dir, manifest)
    except PackageError as e:
        _emit(bus, "error", str(e))
        raise
    except Exception as e:
        _emit(bus, "error", f"{type(e).__name__}: {e}")
        raise PackageError(f"package {version} could not be fetched: {type(e).__name__}: {e}") from e
    finally:
        dest.unlink(missing_ok=True)
    return version


# ---------------------------------------------------------------- pkg-selftest (import every module of a zip inside this runtime)
def selftest_package(zip_path: Path, pubkey: str | None = None, out=print) -> int:
    """`Nebula.exe pkg-selftest <zip>`: structural checks, signature (when a key is known), then import every module of the package in a temp folder.
    Prints the missing imports; returns 0 when everything imports, 1 when a module failed, 2 when the zip is refused."""
    key = hv.PKG_PUBKEY if pubkey is None else pubkey  # pubkey "" = `pkg-selftest --unsigned`: a throwaway-signed or unsigned zip, no signature check
    try:
        manifest = verify(Path(zip_path), None, key, require_signature=bool(key))
    except PackageError as e:
        out(f"REFUSED: {e}")
        return 2
    out(f"package {manifest.version} (min_host {manifest.min_host}, contracts {manifest.contracts}, {len(manifest.files)} files)" + ("" if key else " - signature not checked"))
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vrcn-pkg-") as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if name in (MANIFEST, SIGNATURE) or name.endswith("/"):
                    continue
                dest = root / PurePosixPath(name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(name))
        forget_modules()
        sys.path.insert(0, str(root))
        try:
            modules = sorted(_module_names(root / ROOT))
            for mod in modules:
                try:
                    importlib.import_module(mod)
                except Exception as e:
                    failures.append(f"{mod}: {type(e).__name__}: {e}")
                    out(f"FAIL {mod}: {type(e).__name__}: {e}")
            out(f"{len(modules) - len(failures)}/{len(modules)} modules import")
        finally:
            sys.path.remove(str(root))
            forget_modules()
    return 1 if failures else 0


def _module_names(pkg_root: Path) -> list[str]:
    names = []
    for py in pkg_root.rglob("*.py"):
        rel = py.relative_to(pkg_root.parent).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        names.append(".".join(parts))
    return names


# ---------------------------------------------------------------- test helper: a signed package from a folder or a dict of files
def make_test_package(dest_dir: Path, files: dict[str, str | bytes] | None = None, version: str = "1.0.0", min_host: str = hv.HOST_VERSION,
                      contracts: int = hv.CONTRACTS_VERSION, signing_key=None, extra_entries: dict[str, bytes] | None = None, tamper: dict[str, bytes] | None = None) -> tuple[Path, str, str]:
    """Build `neglect_pkg-<version>.vrcnpkg` in `dest_dir`, signed with a throwaway key (or `signing_key`). `files` maps `vrcn_pkg/...` paths to content
    (default: a minimal package whose `register_all` returns []). `extra_entries` are added to the zip unlisted (to test the whitelist), `tamper`
    replaces file bytes AFTER hashing (to test the per-file check). Returns (zip path, sha256 of the zip, base64 verify key)."""
    import hashlib

    from nacl.signing import SigningKey

    key = signing_key or SigningKey.generate()
    pub = base64.b64encode(bytes(key.verify_key)).decode()
    if files is None:
        files = {
            f"{ROOT}/__init__.py": (f'PKG_VERSION = "{version}"\nMIN_HOST = "{min_host}"\nMODULE_ORDER: list[str] = []\n'
                                   "from vrcn_pkg.contracts_check import CONTRACTS, check\n\n\ndef register_all(app):\n    check(CONTRACTS)\n    return []\n"),
            f"{ROOT}/contracts_check.py": (f"CONTRACTS = {contracts}\n\n\ndef check(expected=CONTRACTS):\n    from vrcn_host.version import CONTRACTS_VERSION\n"
                                           "    if CONTRACTS_VERSION != expected:\n        raise RuntimeError('contract mismatch')\n"),
        }
    blobs = {k: (v.encode() if isinstance(v, str) else v) for k, v in files.items()}
    manifest = {"version": version, "min_host": min_host, "contracts": contracts, "files": {k: hashlib.sha256(v).hexdigest() for k, v in blobs.items()}}
    raw = json.dumps(manifest, indent=1, sort_keys=True).encode()
    sig = base64.b64encode(key.sign(raw).signature)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dest_dir / f"neglect_pkg-{version}.vrcnpkg"
    pad = b"# " + b"x" * PKG_MIN + b"\n"  # the store refuses a zip under PKG_MIN bytes; a real package is far bigger
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST, raw)
        zf.writestr(SIGNATURE, sig)
        for name, data in blobs.items():
            zf.writestr(name, (tamper or {}).get(name, data))
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data)
        zf.comment = pad
    return zip_path, file_sha256(zip_path), pub


__all__ = ["CURRENT", "ENTRY_SUFFIXES", "MANIFEST", "PKG_MAX", "PKG_MIN", "ROOT", "SIGNATURE", "STATES", "Manifest", "PackageError", "ensure", "forget_modules", "install",
           "installed_version", "load", "make_test_package", "package_root", "parse_manifest", "read_current", "rollback", "safe_entry", "selftest_package", "verify",
           "verify_signature", "wipe", "write_current"]

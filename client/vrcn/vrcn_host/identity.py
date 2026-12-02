"""vrcn_host.identity - this PC's Ed25519 device key, ported 1:1 from client/blackbox_reader/reader.py.

The file format of device.json (`server`, `key` = base64 of the DPAPI-wrapped seed, `pub` = base64 verify key, `device_id` = sha256(pub)[:20]) is the
reader's: Nebula takes the reader's file over (paths.migrate_from_blackbox) and keeps the same device_id, so an approved PC stays approved.
On Windows the seed is wrapped by DPAPI (user bound); elsewhere the file is simply not world readable (`protect` / `unprotect` are no-ops)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import sys
from pathlib import Path


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    windll = getattr(ctypes, "windll")  # noqa: B009 - only exists on Windows; getattr keeps pyright quiet on Linux

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    fn = windll.crypt32.CryptProtectData if protect else windll.crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    free = windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        free(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    return _dpapi(data, True) if sys.platform == "win32" else data


def unprotect(data: bytes) -> bytes:
    return _dpapi(data, False) if sys.platform == "win32" else data


def device_id_of(pub_b64: str) -> str:
    """The device id the bot derives from the public key (`blackbox.device_id_of`): the first 20 hex digits of sha256(pub)."""
    return hashlib.sha256(pub_b64.encode()).hexdigest()[:20]


def hardware_hash() -> str:
    """Info for the approver only (it can be faked, the key is the real binding)."""
    return hashlib.sha256(f"{platform.node()}|{platform.machine()}|{os.environ.get('PROCESSOR_IDENTIFIER', '')}".encode()).hexdigest()[:32]


class Identity:
    """This PC: an Ed25519 key pair and the server address, in `<folder>/device.json`."""

    def __init__(self, folder: Path):
        self.path = Path(folder) / "device.json"
        self.cfg: dict = {}
        if self.path.exists():
            try:
                self.cfg = json.loads(self.path.read_text("utf-8"))
            except (OSError, ValueError):
                self.cfg = {}

    @property
    def ready(self) -> bool:
        return bool(self.cfg.get("key") and self.cfg.get("device_id"))

    @property
    def device_id(self) -> str:
        return str(self.cfg.get("device_id", ""))

    @property
    def server(self) -> str:
        return str(self.cfg.get("server", "")).rstrip("/")

    @property
    def pub(self) -> str:
        return str(self.cfg.get("pub", ""))

    def link_url(self) -> str:
        """The Discord login that links this PC to a person (`/bb/link`, the same page the reader uses)."""
        return f"{self.server}/bb/link?d={self.device_id}"

    def create(self, server: str) -> None:
        from nacl.signing import SigningKey

        key = SigningKey.generate()
        pub = base64.b64encode(bytes(key.verify_key)).decode()
        self.cfg = {"server": server.rstrip("/"), "key": base64.b64encode(protect(bytes(key))).decode(), "pub": pub, "device_id": device_id_of(pub)}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cfg), "utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def signing_key(self):
        from nacl.signing import SigningKey

        return SigningKey(unprotect(base64.b64decode(self.cfg["key"])))


__all__ = ["Identity", "device_id_of", "hardware_hash", "protect", "unprotect"]

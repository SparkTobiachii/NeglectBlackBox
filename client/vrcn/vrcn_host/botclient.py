"""vrcn_host.botclient - the signed aiohttp client for the bot (`/bb/v1/*` and `/app/v1/*`), the `BotClient` protocol of the contract.

Signature (unchanged from the Black Box reader, checked by `neglect/blackbox.py authenticate`): headers X-BB-Device / X-BB-Ts / X-BB-Nonce / X-BB-Sig,
Ed25519 over "METHOD\\nPATH\\nTS\\nNONCE\\nsha256(body)"; the path WITHOUT the query string. HTTPS only (the server address comes from device.json);
plain http is allowed for 127.0.0.1 / localhost only (tests). Runs on the asyncio worker thread; never touches widgets."""

from __future__ import annotations

import base64
import hashlib
import json as jsonlib
import logging
import secrets
import ssl
import sys
import time
from pathlib import Path
from typing import Any

import aiohttp

from vrcn_host.contracts import BotError
from vrcn_host.identity import Identity, hardware_hash
from vrcn_host.version import CONTRACTS_VERSION, HOST_VERSION

log = logging.getLogger("vrcn.bot")

DEFAULT_SERVER = "https://crm.neglect404.org"
USER_AGENT = f"Nebula/{HOST_VERSION}"
DOWNLOAD_MAX = 200 * 1024 * 1024
TIMEOUT = aiohttp.ClientTimeout(total=30)
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=300, sock_read=60)
LOCAL_HOSTS = ("http://127.0.0.1", "http://localhost")


def tls_context() -> ssl.SSLContext:
    """HTTPS trust without the Windows *intermediate* store (an old cached cross-signed intermediate there breaks the chain, see reader._tls_context):
    Mozilla's roots (certifi) plus the Windows ROOT store only."""
    try:
        import certifi

        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()
    if sys.platform == "win32":
        enum = getattr(ssl, "enum_certificates", None)
        if enum is not None:
            for der, enc, trust in enum("ROOT"):
                if enc == "x509_asn" and (trust is True or "1.3.6.1.5.5.7.3.1" in trust):
                    try:
                        ctx.load_verify_locations(cadata=der)
                    except ssl.SSLError:
                        pass
    return ctx


def sign_headers(identity: Identity, key, method: str, path: str, raw: bytes) -> dict[str, str]:
    """The four signature headers for one request (`key` = identity.signing_key(), kept by the caller)."""
    ts, nonce = str(time.time()), secrets.token_hex(12)
    msg = f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{hashlib.sha256(raw).hexdigest()}".encode()
    return {"X-BB-Device": identity.device_id, "X-BB-Ts": ts, "X-BB-Nonce": nonce, "X-BB-Sig": base64.b64encode(key.sign(msg).signature).decode()}


class BotClient:
    """`call(method, path, json, params)` -> dict (raises BotError on non-2xx), `download(path, dest)` -> Path, plus the host's own requests:
    `register`, `hello`, `link_url`. One aiohttp session, created lazily on the worker loop; `close()` when the program ends."""

    def __init__(self, identity: Identity, server: str = ""):
        self.identity = identity
        self.base_url = (server or identity.server or DEFAULT_SERVER).rstrip("/")
        self._key = None
        self._session: aiohttp.ClientSession | None = None
        self._ssl: ssl.SSLContext | None = None

    @property
    def device_id(self) -> str:
        return self.identity.device_id

    def link_url(self) -> str:
        return f"{self.base_url}/bb/link?d={self.device_id}"

    def _check_url(self) -> None:
        if not (self.base_url.startswith("https://") or self.base_url.startswith(LOCAL_HOSTS)):
            raise BotError(0, "the server address must be https")

    def _signature(self, method: str, path: str, raw: bytes) -> dict[str, str]:
        if self._key is None:
            self._key = self.identity.signing_key()
        return sign_headers(self.identity, self._key, method, path, raw)

    async def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            if self._ssl is None:
                self._ssl = tls_context()
            self._session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self._ssl), headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    async def call(self, method: str, path: str, json: dict | None = None, params: dict | None = None, signed: bool = True) -> dict:
        self._check_url()
        method = method.upper()
        raw = jsonlib.dumps(json, separators=(",", ":")).encode() if json is not None else b""
        headers = {"Content-Type": "application/json"} if json is not None else {}
        if signed:
            headers.update(self._signature(method, path, raw))
        session = await self.session()
        try:
            async with session.request(method, self.base_url + path, data=raw if json is not None else None, params=params, headers=headers) as resp:
                body = await resp.read()
                if resp.status >= 400:
                    raise BotError(resp.status, _error_text(body, resp.status))
                if not body:
                    return {}
                try:
                    answer = jsonlib.loads(body)
                except ValueError as e:
                    raise BotError(resp.status, "the bot did not answer with JSON") from e
                return answer if isinstance(answer, dict) else {"data": answer}
        except aiohttp.ClientError as e:
            raise BotError(0, f"not reachable: {type(e).__name__}") from e

    async def download(self, path: str, dest: Path) -> Path:
        """A signed GET of a file (the package, the installer the bot offers). The file is kept only when it arrived completely and is not absurdly big."""
        self._check_url()
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        headers = self._signature("GET", path, b"")
        session = await self.session()
        try:
            async with session.get(self.base_url + path, headers=headers, timeout=DOWNLOAD_TIMEOUT) as resp:
                if resp.status >= 400:
                    raise BotError(resp.status, _error_text(await resp.read(), resp.status))
                size = 0
                with open(dest, "wb") as out:  # noqa: ASYNC230 - chunks are small, the file is local
                    async for chunk in resp.content.iter_chunked(1 << 20):
                        size += len(chunk)
                        if size > DOWNLOAD_MAX:
                            raise BotError(0, "the download is too big")
                        out.write(chunk)
        except aiohttp.ClientError as e:
            dest.unlink(missing_ok=True)
            raise BotError(0, f"download failed: {type(e).__name__}") from e
        except BotError:
            dest.unlink(missing_ok=True)
            raise
        return dest

    # ---------------------------------------------------------------- the host's own requests
    async def register(self, name: str) -> dict:
        """`POST /bb/v1/register` (unsigned: the bot does not know the key yet). The person then finishes the Discord login at `link_url()`."""
        return await self.call("POST", "/bb/v1/register", {"name": name[:60], "pubkey": self.identity.pub, "hw": hardware_hash(), "version": HOST_VERSION}, signed=False)

    async def hello(self, loc: str = "", pkg_version: str = "", stage: int = 1, vrchat: bool | None = None, pkg_error: str = "") -> dict:
        """`POST /app/v1/hello`: who am I, what do I run, is there a new host / package? Every 300 s and on demand."""
        body: dict[str, Any] = {"loc": loc, "host_version": HOST_VERSION, "pkg_version": pkg_version, "stage": stage, "contracts": CONTRACTS_VERSION}
        if vrchat is not None:
            body["vrchat"] = bool(vrchat)
        if pkg_error:
            body["pkg_error"] = pkg_error[:300]
        return await self.call("POST", "/app/v1/hello", body)


def _error_text(body: bytes, status: int) -> str:
    try:
        text = jsonlib.loads(body or b"{}").get("error", "")
    except (ValueError, AttributeError):
        text = ""
    return str(text or f"HTTP {status}")


__all__ = ["DEFAULT_SERVER", "DOWNLOAD_MAX", "USER_AGENT", "BotClient", "BotError", "sign_headers", "tls_context"]

"""vrcn_host.contracts - the plugin contract between the Nebula host (named VRCN up to 1.3.4; stage 1, public) and the Neglect package `vrcn_pkg` (stage 2, private).

FROZEN at CONTRACTS_VERSION = 1 (vrcn_host/version.py). A change here is a new contract version and goes through the integrator (workstream A) only;
every package module imports from this file and nothing else of the host.

What is in here
  NavEntry        one entry of the left navigation (group Personal / Neglect / Tools); the host hides entries whose `needs` are not in the device's rights
  Bus             the Qt signals the host and the package talk through (worker thread -> UI thread). Every payload is plain data (str / bool / dict),
                  never a widget, so a signal may be emitted from the asyncio worker
  AppContext      everything a package module gets: versions, paths, settings, theme, bus, the signed bot client, rights, the local databases, `run`
                  (schedule a coroutine on the worker loop) and `call_ui` (run a function on the UI thread); `register_*` to add navigation entries,
                  right-column panels, settings pages and tray actions
  Protocols       VrcApi / VrcWs / AccountVault (filled by workstream B), LocalDb + Db, Osc (workstream F), Paths, Settings, Theme, BotClient (host)

Qt and the tests
  This module imports PySide6 (the host always has it; `Bus` is a QObject). The dataclasses and Protocols themselves do not need Qt, but there is
  deliberately no Qt-free twin: Qt-free tests use the `fake_ctx` fixture of tests/vrcn/conftest.py (FakeBus with connect()/emit() stand-ins, FakeBot,
  FakeApi, an in-memory LocalDb) and never import this module; Qt tests use `qt_app` (QT_QPA_PLATFORM=offscreen).

Threading rule
  Package code runs on the UI thread unless it is inside a coroutine given to `ctx.run(...)`; coroutines run on the ONE asyncio worker thread and
  never touch widgets - they emit Bus signals or use `ctx.call_ui(fn)`. The `Db` methods are synchronous and meant for the worker thread.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from PySide6.QtCore import QObject, Signal

NavGroup = Literal["Personal", "Neglect", "Tools"]
NAV_GROUPS: tuple[NavGroup, ...] = ("Personal", "Neglect", "Tools")


# ---------------------------------------------------------------- navigation
@dataclass(frozen=True)
class NavEntry:
    """One entry of the left navigation.

    group    Personal (own VRChat account, no Neglect data), Neglect (staff features, need rights) or Tools
    key      unique id, lowercase (`"feed"`, `"monitor"`, `"groups.analytics"`); the host remembers the last open key in the settings
    label    what the navigation shows
    icon     name of an icon the theme knows (`Theme.icon(name)`), or a path to an .svg inside the package
    factory  `factory(ctx) -> QWidget`, called ONCE when the entry is first opened (lazy); the widget lives in the host's stacked widget after that
    order    sort key inside the group (lower first); the stubs leave gaps of 10
    needs    web module rights (crm_ext.WEB_MODULES keys, e.g. `("dept_vrcn",)`) that must ALL be >= 1 in `ctx.rights`; the host hides the entry otherwise
    badge    `badge(ctx) -> str` for a small counter / dot next to the label (`""` = none); evaluated on the UI thread when the host refreshes the nav
    """

    group: NavGroup
    key: str
    label: str
    icon: str
    factory: Callable[[AppContext], Any]
    order: int = 100
    needs: tuple[str, ...] = ()
    badge: Callable[[AppContext], str] | None = None


@dataclass(frozen=True)
class RightPanel:
    """A panel of the right column (friends online, alerts, ...). `factory(ctx) -> QWidget`; same `needs` rule as NavEntry."""

    key: str
    label: str
    factory: Callable[[AppContext], Any]
    order: int = 100
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class SettingsPage:
    """A page of the settings dialog. `factory(ctx) -> QWidget`; the host saves `ctx.settings` when the dialog closes."""

    key: str
    label: str
    factory: Callable[[AppContext], Any]
    order: int = 100
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class TrayAction:
    """An entry of the tray menu. `callback(ctx)` runs on the UI thread."""

    key: str
    label: str
    callback: Callable[[AppContext], None]
    order: int = 100
    needs: tuple[str, ...] = ()


# ---------------------------------------------------------------- signals
class Bus(QObject):
    """The signals of the program. Payloads are plain data; the sender never waits for the receivers.

    Host (stage 1)
      bot_status(str)              "ok" | "offline" | "pending" | "revoked" | "error" - the last `/app/v1/hello`
      rights_changed(dict)         module -> level (crm_ext.module_levels of the linked person), after every hello that changed them
      package_state(str, str)      state ("none" | "downloading" | "verifying" | "installing" | "loaded" | "wiped" | "error"), package version or error text
      theme_changed(dict)          the resolved token dict after Theme.apply() (mode / base / override / custom QSS change)
      vrchat_running(bool)         VRChat.exe seen / gone (process watch, every few seconds)
    Accounts (B)
      account_switched(dict)       the active account {"id", "display_name", "user_id"} or {} when none is active
      api_status(str)              "ok" | "auth" (login needed) | "offline" | "ratelimited"
      ws_status(str)               "connected" | "disconnected" | "reconnecting"
      ws_event(str, dict)          raw pipeline event: type (friend-online, notification, group-...) and its content dict
      friend_online(dict)          {"user_id", "display_name", "location", "world_name", ...}
      friend_offline(dict)         {"user_id", "display_name"}
      friend_location(dict)        {"user_id", "display_name", "location", "world_name", "travelling"}
      friend_update(dict)          profile fields that changed {"user_id", "fields": {...}}
      notification(dict)           a VRChat notification {"id", "type", "sender_user_id", "sender_username", "message", "details", "created_at"}
    Recorder (D)
      gamelog(dict)                one parsed log event in the shape of neglect/blackbox_parse.py ({"ts", "kind", "loc", "data", "eid"})
      instance_changed(str)        the location the player is in ("" after leaving)
      player_joined(dict)          {"user_id", "display_name", "loc", "ts"}
      player_left(dict)            {"user_id", "display_name", "loc", "ts"}
      recorder_status(str)         "idle" | "reading" | "tracking" | "paused" | "error"
      layer_updated(dict)          usr -> Neglect layer {"tags", "risk", "staff", "watch", "flagged", "blacklist", "visits"} (from `/app/v1/lookup`)
      alert(dict)                  {"kind": "watchlist" | "same_avatar" | "crash" | ..., "level": "info" | "warn" | "danger", "title", "text", "usr", "loc"}
    Groups (E)
      group_instance_opened(dict)  {"group_id", "group_name", "location", "world_name", "ts"} from a group pipeline event
    """

    bot_status = Signal(str)
    rights_changed = Signal(dict)
    package_state = Signal(str, str)
    theme_changed = Signal(dict)
    vrchat_running = Signal(bool)
    account_switched = Signal(dict)
    api_status = Signal(str)
    ws_status = Signal(str)
    ws_event = Signal(str, dict)
    friend_online = Signal(dict)
    friend_offline = Signal(dict)
    friend_location = Signal(dict)
    friend_update = Signal(dict)
    notification = Signal(dict)
    gamelog = Signal(dict)
    instance_changed = Signal(str)
    player_joined = Signal(dict)
    player_left = Signal(dict)
    recorder_status = Signal(str)
    layer_updated = Signal(dict)
    alert = Signal(dict)
    group_instance_opened = Signal(dict)


BUS_SIGNALS: tuple[str, ...] = (
    "bot_status", "rights_changed", "package_state", "theme_changed", "vrchat_running", "account_switched", "api_status", "ws_status", "ws_event",
    "friend_online", "friend_offline", "friend_location", "friend_update", "notification", "gamelog", "instance_changed", "player_joined", "player_left",
    "recorder_status", "layer_updated", "alert", "group_instance_opened",
)


# ---------------------------------------------------------------- protocols the host provides
@runtime_checkable
class Paths(Protocol):
    """Where Nebula keeps its files (vrcn_host/paths.py). %APPDATA%\\Nebula for data, %LOCALAPPDATA%\\Nebula for program + package + updates."""

    appdata: Path  # %APPDATA%\Nebula (%APPDATA%\VRCN up to host 1.3.4)
    localdata: Path  # %LOCALAPPDATA%\Nebula
    device_file: Path  # appdata/device.json (taken over from the Black Box reader: same device_id)
    settings_file: Path  # appdata/settings.json
    personal_db: Path  # appdata/vrcn.sqlite3 - friend log, favourites, account vault (stays on the PC)
    neglect_db: Path  # appdata/neglect.sqlite3 - Neglect data, deleted by `package.wipe()`
    logs: Path  # appdata/logs
    pkg_dir: Path  # localdata/pkg (one folder per version + current.json)
    updates: Path  # localdata/updates
    vrchat_log_dir: Path  # %LOCALAPPDATA%Low\VRChat\VRChat
    vrchat_pictures: Path  # Pictures\VRChat


@runtime_checkable
class Settings(Protocol):
    """settings.json, flat keys with dots (`"overlay.corner"`). Values are JSON types. `save()` writes the file (the host also saves on exit)."""

    def get(self, key: str, default: Any = None) -> Any: ...

    def set(self, key: str, value: Any) -> None: ...

    def all(self) -> dict[str, Any]: ...

    def save(self) -> None: ...


@runtime_checkable
class Theme(Protocol):
    """The theme engine (vrcn_host/theme): named base themes with semantic tokens (bg0..bg4, text/text2/text3, accent, ok/warn/danger/info, trust_*,
    chart1..6, fonts, radii, density), user overrides, a QSS template and a QPalette. RULE: no literal colours in package code - read `color()` /
    `rgba()` at paint time, use `{token}` templates through `add_qss()` (re-rendered on every theme change) and `role` / `tone` properties base.qss styles.
    Additions since the first package release are marked (+); they are additive, CONTRACTS_VERSION stays 1."""

    tokens: dict[str, str]  # resolved semantic tokens (Qt-ready strings) + the old noir names (bg, muted, red2, card2, ...) mapped onto them
    mode: str  # (+) "dark" | "light" | "system"
    base: str  # (+) the base theme name ("midnight", "daylight", "noir", "amoled")
    is_dark: bool  # (+) from the luminance of the content background

    def color(self, name: str) -> str: ...  # a token as a Qt-usable colour string (#rrggbb or rgba(r, g, b, 0-255))

    def rgba(self, name: str, alpha: float) -> str: ...  # (+) the token's colour with another alpha (0..1), as rgba(...)

    def font(self, role: str = "") -> Any: ...  # (+) a QFont: "" body, "h1", "h2", "section", "mono", "small"

    def metric(self, name: str, default: int = 0) -> int: ...  # (+) a size token in px (radius_md, nav_width, row_height, control_height, pad, ...)

    def qss(self, extra: str = "") -> str: ...  # the host stylesheet + every add_qss template + custom QSS (+ `extra`), `{token}` placeholders filled in

    def add_qss(self, text: str) -> None: ...  # (+) a package QSS template with `{token}` placeholders; rendered afresh on every theme change

    def apply(self, app: Any, bus: Any = None) -> dict[str, str]: ...  # (+) palette + stylesheet + repolish + Bus.theme_changed; returns the tokens

    def icon(self, name: str, colour: str | None = None) -> Any: ...  # path to an .svg of the host (""); with a colour token: a tinted QIcon (+)


@runtime_checkable
class BotClient(Protocol):
    """Signed requests to the bot (`/bb/v1/*` and `/app/v1/*`; Ed25519 over METHOD, PATH, TS, NONCE, sha256(body) like the Black Box reader).
    `call` raises `BotError(status, text)` on a non-2xx answer; `download` streams a file (the package) to `dest` and returns it."""

    device_id: str
    base_url: str

    async def call(self, method: str, path: str, json: dict | None = None, params: dict | None = None) -> dict: ...

    async def download(self, path: str, dest: Path) -> Path: ...


class BotError(Exception):
    """A non-2xx answer of the bot. `status` is the HTTP status, `text` the bot's error text ("not approved yet", "revoked", ...)."""

    def __init__(self, status: int, text: str):
        super().__init__(f"{status}: {text}")
        self.status, self.text = status, text


# ---------------------------------------------------------------- local databases
@runtime_checkable
class Db(Protocol):
    """One SQLite file, used from the worker thread. `migrate(name, steps)` runs the steps of `name` that have not run yet (a table `_migrations`
    remembers name + count, like neglect/database.py MIGRATIONS per feature)."""

    path: Path

    def fetch(self, sql: str, params: tuple | list = ()) -> list[tuple]: ...

    def fetchone(self, sql: str, params: tuple | list = ()) -> tuple | None: ...

    def write(self, sql: str, params: tuple | list = ()) -> int: ...  # commits; returns lastrowid (INSERT) or rowcount

    def executemany(self, sql: str, rows: list[tuple] | list[list]) -> int: ...  # commits; returns rowcount

    def migrate(self, name: str, steps: list[str]) -> int: ...  # returns how many steps ran


@runtime_checkable
class LocalDb(Protocol):
    """The two files: `personal` (vrcn.sqlite3, stays on the PC) and `neglect` (neglect.sqlite3, wiped with the package)."""

    personal: Db
    neglect: Db


# ---------------------------------------------------------------- protocols filled by the package (workstream B accounts, F overlay)
@runtime_checkable
class VrcApi(Protocol):
    """The VRChat REST API of the ACTIVE account (aiohttp, own User-Agent `VRCN/<version>` of the package, 429 Retry-After, TTL cache, at most 2 requests at once).
    `ttl` seconds > 0 answers a GET from the cache when it is that fresh. Raises `ApiError(status, text)`; 401 marks the account for a re-login."""

    user_id: str  # usr_ of the active account ("" when nobody is logged in)
    auth_cookie: str  # the `auth` cookie value ("" when nobody is logged in) - for the pipeline socket only, never logged
    ready: bool

    async def get(self, path: str, params: dict | None = None, ttl: float = 0) -> Any: ...

    async def post(self, path: str, json: dict | None = None, params: dict | None = None) -> Any: ...

    async def put(self, path: str, json: dict | None = None, params: dict | None = None) -> Any: ...

    async def delete(self, path: str, params: dict | None = None) -> Any: ...

    async def user(self, user_id: str, ttl: float = 300) -> dict: ...

    async def world(self, world_id: str, ttl: float = 3600) -> dict: ...

    async def friends(self, offline: bool = False) -> list[dict]: ...


class ApiError(Exception):
    """A non-2xx answer of the VRChat API."""

    def __init__(self, status: int, text: str):
        super().__init__(f"{status}: {text}")
        self.status, self.text = status, text


@runtime_checkable
class VrcWs(Protocol):
    """The VRChat pipeline socket of the active account (wss://pipeline.vrchat.cloud/?authToken=...): reconnects with backoff, 401 -> re-login,
    every frame becomes `Bus.ws_event` + the typed friend_* / notification / group signals."""

    connected: bool

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


@runtime_checkable
class AccountVault(Protocol):
    """Several saved VRChat accounts, one active. Credentials and cookies are DPAPI-encrypted (entropy = the device public key) in the personal database.
    `login_start` returns {"state": "ok"} or {"state": "2fa", "methods": ["totp", "emailOtp", ...]}; `login_2fa` finishes it. Account dicts carry
    {"id", "display_name", "user_id", "active", "last_login"} and never a secret."""

    def list(self) -> list[dict]: ...

    def active(self) -> dict | None: ...

    async def switch(self, account_id: str) -> dict: ...  # resets the cookie jar, restarts the socket, emits account_switched

    def remove(self, account_id: str) -> None: ...

    async def login_start(self, username: str, password: str, remember: bool = True) -> dict: ...

    async def login_2fa(self, code: str, method: str = "totp") -> dict: ...


@runtime_checkable
class Osc(Protocol):
    """OSC to VRChat (UDP 127.0.0.1:9000, own encoder). `chatbox` is off by default (settings `osc.chatbox`): `send` of `/chatbox/input` is refused then."""

    def send(self, address: str, *args: Any) -> None: ...

    def chatbox(self, text: str, immediate: bool = True, notify: bool = False) -> None: ...


# ---------------------------------------------------------------- the context
@dataclass
class AppContext:
    """Everything a package module gets (one instance per program run). Created by the host, the `api / ws / accounts / osc` slots are filled by the
    package modules that own them (accounts -> api, ws, accounts; overlay -> osc) BEFORE later modules in MODULE_ORDER register.

    rights   module -> level of the linked person (crm_ext.module_levels), from the last hello; `has()` checks a NavEntry-style `needs`
    me       {"discord_id", "name", "rank", "vrc_id"} from hello (what the bot knows about the linked person)
    run      `run(coro) -> concurrent.futures.Future`: schedule a coroutine on the worker loop (thread-safe, may be called from the UI thread)
    call_ui  `call_ui(fn)`: run `fn()` on the UI thread (queued; may be called from the worker)
    """

    host_version: str
    pkg_version: str
    paths: Paths
    settings: Settings
    theme: Theme
    bus: Bus
    bot: BotClient
    rights: dict[str, int]
    me: dict[str, Any]
    db: LocalDb
    run: Callable[[Awaitable[Any]], Future]
    call_ui: Callable[[Callable[[], Any]], None]
    api: VrcApi | None = None
    ws: VrcWs | None = None
    accounts: AccountVault | None = None
    osc: Osc | None = None
    nav: list[NavEntry] = field(default_factory=list)
    right_panels: list[RightPanel] = field(default_factory=list)
    settings_pages: list[SettingsPage] = field(default_factory=list)
    tray_actions: list[TrayAction] = field(default_factory=list)

    def has(self, *needs: str) -> bool:
        """True when every named right is >= 1 in `rights` (no names = True)."""
        return all(self.rights.get(n, 0) >= 1 for n in needs)

    def register_nav(self, entry: NavEntry) -> NavEntry:
        if entry.group not in NAV_GROUPS:
            raise ValueError(f"unknown nav group {entry.group!r}")
        if any(e.key == entry.key for e in self.nav):
            raise ValueError(f"nav key {entry.key!r} is registered twice")
        self.nav.append(entry)
        return entry

    def register_right_panel(self, key: str, label: str, factory: Callable[[AppContext], Any], order: int = 100, needs: tuple[str, ...] = ()) -> RightPanel:
        if any(p.key == key for p in self.right_panels):
            raise ValueError(f"right panel {key!r} is registered twice")
        panel = RightPanel(key, label, factory, order, needs)
        self.right_panels.append(panel)
        return panel

    def register_settings_page(self, key: str, label: str, factory: Callable[[AppContext], Any], order: int = 100, needs: tuple[str, ...] = ()) -> SettingsPage:
        if any(p.key == key for p in self.settings_pages):
            raise ValueError(f"settings page {key!r} is registered twice")
        page = SettingsPage(key, label, factory, order, needs)
        self.settings_pages.append(page)
        return page

    def register_tray_action(self, key: str, label: str, callback: Callable[[AppContext], None], order: int = 100, needs: tuple[str, ...] = ()) -> TrayAction:
        if any(a.key == key for a in self.tray_actions):
            raise ValueError(f"tray action {key!r} is registered twice")
        action = TrayAction(key, label, callback, order, needs)
        self.tray_actions.append(action)
        return action

    def visible_nav(self) -> list[NavEntry]:
        """The entries the current rights allow, sorted by group order then `order`."""
        return sorted((e for e in self.nav if self.has(*e.needs)), key=lambda e: (NAV_GROUPS.index(e.group), e.order, e.key))


__all__ = [
    "BUS_SIGNALS", "NAV_GROUPS", "AccountVault", "ApiError", "AppContext", "BotClient", "BotError", "Bus", "Db", "LocalDb", "NavEntry", "NavGroup", "Osc",
    "Paths", "RightPanel", "Settings", "SettingsPage", "Theme", "TrayAction", "VrcApi", "VrcWs",
]

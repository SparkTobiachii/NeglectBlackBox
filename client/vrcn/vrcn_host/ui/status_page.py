"""vrcn_host.ui.status_page - the one page stage 1 has: this device (id, link, approval), the bot connection, the host update, the VRChat session
(host 1.3.0), quick actions (host 1.3.0, only with the package), the package, and the live tail of the log. Reads a `HostState` (vrcn_host.main) and refreshes on `Bus.bot_status / package_state / rights_changed` and on a 2 s timer for the log."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from vrcn_host.contracts import Bus
from vrcn_host.theme import Theme
from vrcn_host.ui.widgets import Card, PageHeader, Pill, button, label
from vrcn_host.version import CONTRACTS_VERSION, HOST_VERSION


@dataclass
class HostState:
    """What the host knows about itself; written by the hello loop (worker) through `call_ui`, read by the status page (UI thread)."""

    device_id: str = ""
    server: str = ""
    link_url: str = ""
    bot: str = "offline"  # ok | offline | pending | revoked | error
    status: str = ""  # the device status the bot answered: pending | approved | revoked
    linked: bool = False
    me: dict = field(default_factory=dict)
    rights: dict = field(default_factory=dict)
    last_hello: float = 0.0
    error: str = ""
    latest_host: dict | None = None
    update: str = ""  # "" | "checking" | "downloading" | "up to date" | "refused" | "installing"
    package: str = "none"  # package_state words
    package_version: str = ""
    package_text: str = ""
    stage: int = 1
    no_pkg: bool = False

    def bot_pill(self) -> tuple[str, str]:
        if self.bot == "offline":
            return "not reachable", "warn"
        if self.bot == "error":
            return self.error or "error", "danger"
        if self.bot == "revoked":
            return "revoked", "danger"
        if not self.linked:
            return "Discord login not finished", "warn"
        if self.status == "pending":
            return "waiting for approval", "warn"
        if self.status == "approved":
            return "approved", "ok"
        return self.status or "-", "plain"

    def package_pill(self) -> tuple[str, str]:
        if self.no_pkg:
            return "disabled (--no-pkg)", "plain"
        words = {"none": ("no package", "plain"), "downloading": ("downloading", "info"), "verifying": ("verifying", "info"), "installing": ("installing", "info"),
                 "loaded": (f"loaded {self.package_version}", "ok"), "wiped": ("removed", "warn"), "error": ("refused", "danger")}
        return words.get(self.package, (self.package, "plain"))


def tail_lines(path: Path, n: int = 80) -> list[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return list(deque(f, maxlen=n))
    except OSError:
        return []


ACCESS_WORDS = {"public": "Public", "hidden": "Friends+", "friends": "Friends", "private": "Invite", "invite": "Invite", "invite+": "Invite+",
                "group": "Group", "group+": "Group+", "group public": "Group public"}
# quick actions of the status page: (label, icon, kind, target) - kind "page" opens a nav entry, "tray" runs a tray action; shown only when it exists
# host 1.3.3 (owner request): "Launch VRChat" on the VRChat card. Steam starts the game with the person's own launch options (Steam > VRChat >
# Properties); the button hides while VRChat runs (Bus.vrchat_running, sent by the package's recorder) and waits LAUNCH_WAIT_MS after a click.
VRCHAT_LAUNCH_URL = "steam://rungameid/438100"
LAUNCH_WAIT_MS = 45_000
# host 2.0.1: VRChat's local profiles (launch option `--profile=<n>`, each profile keeps its own VRChat login). Two plain settings keys (any package
# or the person may write them; the host only reads them): the profile number to start and a display label. Profile 0 = VRChat's default = the
# plain rungameid URL above; n > 0 = Steam's run-with-arguments form `steam://run/<appid>//<args>/` (Valve's "Steam browser protocol").
VRCHAT_APP_ID = 438100
LAUNCH_PROFILE_KEY = "launch.profile"
LAUNCH_LABEL_KEY = "launch.profile_label"
MAX_PROFILE = 99


def launch_profile(settings: Any) -> tuple[int, str]:
    """(profile number, label) from the settings; anything missing or invalid = (0, "")."""
    if settings is None:
        return 0, ""
    try:
        raw, label = settings.get(LAUNCH_PROFILE_KEY, 0), settings.get(LAUNCH_LABEL_KEY, "")
    except Exception:
        return 0, ""
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = 0
    n = n if 0 <= n <= MAX_PROFILE else 0
    return n, str(label or "").strip()


def launch_url(profile: int = 0) -> str:
    """The Steam URL that starts VRChat with `profile`: 0 -> `steam://rungameid/438100` (unchanged), n -> `steam://run/438100//--profile=n/` (args
    URL-quoted; `-` and `=` are safe path characters and stay as they are)."""
    if profile <= 0:
        return VRCHAT_LAUNCH_URL
    return f"steam://run/{VRCHAT_APP_ID}//{quote(f'--profile={int(profile)}', safe='-=')}/"


def launch_profile_text(profile: int, label: str = "") -> str:
    """The line under the Launch VRChat button ("" when nothing is known: profile 0 without a label = the old behaviour)."""
    if profile <= 0 and not label:
        return ""
    who = f" ({label})" if label else ""
    return f"Starts VRChat profile {profile}{who}" + (" - VRChat's default profile." if profile <= 0 else ".")


QUICK_ACTIONS: tuple[tuple[str, str, str, str], ...] = (
    ("Monitor", "eye", "page", "monitor"), ("Launch", "launch", "page", "tools.launch"), ("Overlay", "overlay", "tray", "overlay.toggle"),
    ("Logs", "log", "page", "tools.logs"),
)


class SessionInfo:
    """What the Status page shows about the running VRChat session, fed from the Bus (`vrchat_running`, `gamelog` room_enter / room_leave,
    `player_joined` / `player_left`). Plain Python so it is testable without widgets; `clock` is injectable."""

    def __init__(self, clock=None):
        import time

        self.clock = clock or time.time
        self.running: bool | None = None  # None = the process watch has not answered yet
        self.world = ""
        self.access = ""
        self.instance = ""
        self.since = 0.0
        self.players: set[str] = set()

    def on_vrchat(self, running: bool) -> None:
        """Host 1.3.4: a room is only shown while VRChat really runs. Closed = forget the room; closed -> running (a fresh start) = forget it too
        (a room that came in while VRChat was closed is the replay of an old log, not where the person is now)."""
        was, self.running = self.running, bool(running)
        if not running or was is False:
            self.world, self.access, self.instance, self.since = "", "", "", 0.0
            self.players.clear()

    def on_gamelog(self, ev: dict) -> None:
        kind, data = ev.get("kind"), ev.get("data") or {}
        if kind == "room_enter" and self.running is False:
            return  # VRChat is known to be closed: an old log, nobody is in that world now
        if kind == "room_enter":
            self.world = str(data.get("world_name") or data.get("world") or "")
            self.access = str(data.get("access") or "")
            self.instance = str(data.get("instance") or "")
            self.since = float(ev.get("ts") or self.clock())
            self.players.clear()
        elif kind == "room_leave":
            self.world, self.access, self.instance, self.since = "", "", "", 0.0
            self.players.clear()

    def on_join(self, p: dict) -> None:
        uid = str(p.get("user_id") or p.get("display_name") or "")
        if uid:
            self.players.add(uid)

    def on_leave(self, p: dict) -> None:
        self.players.discard(str(p.get("user_id") or p.get("display_name") or ""))

    def in_room(self) -> bool:
        return self.running is True and bool(self.world or self.instance)

    def access_word(self) -> str:
        return ACCESS_WORDS.get(self.access, self.access.title() if self.access else "-")

    def duration(self) -> str:
        if not self.since:
            return "-"
        secs = max(0, int(self.clock() - self.since))
        h, rest = divmod(secs, 3600)
        return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


class QuickAction(QToolButton):
    """A square glass tile: the icon over a short label (`QToolButton#quickaction`, text under the icon)."""

    def __init__(self, text: str, icon: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setObjectName("quickaction")
        self.icon_name = icon
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(92, 72)
        self.retint()

    def retint(self) -> None:
        from PySide6.QtCore import QSize

        self.setIcon(Theme.current().qicon(self.icon_name, "text"))
        self.setIconSize(QSize(22, 22))


class StatusPage(QWidget):
    """The host's Status page (host 1.3.0 layout): page header + version pill; This PC | Program; VRChat session (world, instance, players, time
    from the Bus) | Quick actions (only actions that exist: `set_shell(window)` lets the page open nav entries / run tray actions); the Neglect
    package; the live log (tail of nebula.log, refreshed every 2 s, "Clear" empties the view until new lines arrive)."""

    def __init__(self, state: HostState, bus: Bus | None = None, log_file: Path | None = None, on_check: Callable[[], None] | None = None,
                 open_url: Callable[[str], object] | None = None, parent: QWidget | None = None, settings: Any = None):
        super().__init__(parent)
        self.state, self.log_file, self.on_check = state, log_file, on_check
        self.settings = settings  # host 2.0.1: launch.profile / launch.profile_label; without it the shell's ctx.settings (set_shell)
        self._profile_hooked = False
        self.open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.session = SessionInfo()
        self.shell: Any = None
        self.actions: dict[str, QuickAction] = {}
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)
        self.header = PageHeader("Status", "Your Nebula at a glance: this PC, the program, VRChat and the log.")
        self.version_pill = Pill(f"v{HOST_VERSION} · contract {CONTRACTS_VERSION}", "plain")
        self.header.actions.addWidget(self.version_pill, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.header)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        lay.addLayout(grid)

        self.card_device = Card("This PC")
        self.device_id = self.card_device.add_row("Device", "-", "mono")[1]
        self.server = self.card_device.add_row("Bot", "-", "mono")[1]
        row = QHBoxLayout()
        row.addWidget(label("State", "muted"))
        row.addStretch(1)
        self.bot_pill = Pill("-", "plain")
        row.addWidget(self.bot_pill)
        self.card_device.body.addLayout(row)
        self.me = self.card_device.add_row("Linked to", "-")[1]
        self.btn_login = button("Log in with Discord", "primary", self._login)
        self.btn_login.setToolTip("Opens the browser: the Discord login proves who sits at this PC. The DEV owner then approves it in the dashboard.")
        self.card_device.add(self.btn_login)
        grid.addWidget(self.card_device, 0, 0)

        self.card_update = Card("Program")
        self.card_update.add_row("Installed", HOST_VERSION)
        self.latest = self.card_update.add_row("Newest", "-")[1]
        self.update_text = self.card_update.add_row("Update", "-")[1]
        self.btn_check = button("Check for updates", "secondary", self._check, icon="refresh")
        self.card_update.add(self.btn_check)
        grid.addWidget(self.card_update, 0, 1)

        self.card_vrc = Card("VRChat")
        vh = self.card_vrc.header
        self.vrc_pill = Pill("not running", "plain")
        if vh is not None:
            self.card_vrc.body.removeWidget(vh)
            top = QHBoxLayout()
            top.addWidget(vh)
            top.addStretch(1)
            top.addWidget(self.vrc_pill)
            self.card_vrc.body.insertLayout(0, top)
        self.vrc_world = self.card_vrc.add_row("World", "-")[1]
        self.vrc_access = self.card_vrc.add_row("Instance", "-")[1]
        self.vrc_players = self.card_vrc.add_row("Players", "-")[1]
        self.vrc_time = self.card_vrc.add_row("Time in instance", "-")[1]
        self.btn_launch = button("Launch VRChat", "primary", self.launch_vrchat, icon="play")
        self.btn_launch.setToolTip("Steam starts VRChat with your own launch options (Steam > VRChat > Properties).")
        self.profile_note = label("", "muted")
        self.profile_note.setObjectName("launchProfile")
        self.profile_note.setWordWrap(True)
        self.profile_note.hide()
        self.launch_note = label("", "muted")
        self.launch_note.setWordWrap(True)
        self.launch_note.hide()
        launch_row = QHBoxLayout()
        launch_row.addWidget(self.btn_launch)
        launch_row.addStretch(1)
        self.card_vrc.body.addLayout(launch_row)
        self.card_vrc.add(self.profile_note)
        self.card_vrc.add(self.launch_note)
        self._launch_timer = QTimer(self)
        self._launch_timer.setSingleShot(True)
        self._launch_timer.setInterval(LAUNCH_WAIT_MS)
        self._launch_timer.timeout.connect(self.reset_launch)
        grid.addWidget(self.card_vrc, 1, 0)

        self.card_actions = Card("Quick actions")
        self.actions_row = QHBoxLayout()
        self.actions_row.setSpacing(8)
        self.card_actions.body.addLayout(self.actions_row)
        self.actions_hint = label("Actions appear once the Neglect package is loaded.", "muted")
        self.actions_hint.setWordWrap(True)
        self.card_actions.add(self.actions_hint)
        self.card_actions.body.addStretch(1)
        grid.addWidget(self.card_actions, 1, 1)

        self.card_pkg = Card("Neglect package")
        row = QHBoxLayout()
        row.addWidget(label("State", "muted"))
        row.addStretch(1)
        self.pkg_pill = Pill("-", "plain")
        row.addWidget(self.pkg_pill)
        self.card_pkg.body.addLayout(row)
        self.pkg_text = label("", "muted")
        self.pkg_text.setWordWrap(True)
        self.card_pkg.add(self.pkg_text)
        self.rights = label("", "small")
        self.rights.setWordWrap(True)
        self.card_pkg.add(self.rights)
        grid.addWidget(self.card_pkg, 2, 0, 1, 2)

        self.card_log = Card("")
        head = QHBoxLayout()
        head.addWidget(label("Live log", "h2"))
        self.live_pill = Pill("live", "danger")
        head.addWidget(self.live_pill)
        head.addStretch(1)
        self.btn_clear = button("Clear", "ghost", self.clear_log)
        head.addWidget(self.btn_clear)
        self.card_log.body.addLayout(head)
        self.log = QPlainTextEdit()
        self.log.setObjectName("logtail")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(160)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.card_log.add(self.log)
        lay.addWidget(self.card_log, 1)
        if bus is not None:
            bus.bot_status.connect(lambda _v: self.refresh())
            bus.package_state.connect(lambda _s, _t: self.refresh())
            bus.rights_changed.connect(lambda _r: self.refresh())
            bus.vrchat_running.connect(lambda v: (self.session.on_vrchat(v), self.refresh_session()))
            bus.gamelog.connect(lambda ev: (self.session.on_gamelog(ev), self.refresh_session()) if isinstance(ev, dict) else None)
            bus.player_joined.connect(lambda pl: (self.session.on_join(pl), self.refresh_session()) if isinstance(pl, dict) else None)
            bus.player_left.connect(lambda pl: (self.session.on_leave(pl), self.refresh_session()) if isinstance(pl, dict) else None)
            bus.theme_changed.connect(lambda _t: [a.retint() for a in self.actions.values()])
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh_log)
        self.timer.timeout.connect(self.refresh_session)
        self.timer.start()
        self._last_log = ""
        self._cleared_at = ""
        self.refresh()
        self.refresh_log()
        self.refresh_session()

    # -- quick actions (the shell hands itself over once it exists)
    def set_shell(self, shell: Any) -> None:
        self.shell = shell
        self.rebuild_actions()
        self.hook_profile()
        self.refresh_profile()

    # -- VRChat profile of the launch (host 2.0.1)
    def launch_settings(self) -> Any:
        if self.settings is not None:
            return self.settings
        ctx = getattr(self.shell, "ctx", None)
        return getattr(ctx, "settings", None)

    def hook_profile(self) -> None:
        """Redraw the profile line when `launch.profile*` changes (the setter may be the worker thread: hop to the UI thread via ctx.call_ui)."""
        settings = self.launch_settings()
        on_change = getattr(settings, "on_change", None)
        if self._profile_hooked or not callable(on_change):
            return
        ctx = getattr(self.shell, "ctx", None)
        call_ui = getattr(ctx, "call_ui", None)
        on_change(LAUNCH_PROFILE_KEY, lambda _k, _v: call_ui(self.refresh_profile) if callable(call_ui) else None)
        self._profile_hooked = True

    def current_profile(self) -> tuple[int, str]:
        return launch_profile(self.launch_settings())

    def refresh_profile(self) -> None:
        text = launch_profile_text(*self.current_profile())
        self.profile_note.setText(text)
        self.profile_note.setVisible(bool(text) and not self.session.running)

    def available_actions(self) -> list[tuple[str, str, str, str]]:
        shell = self.shell
        if shell is None:
            return []
        entries = getattr(shell, "entries", {}) or {}
        ctx = getattr(shell, "ctx", None)
        trays = {a.key for a in getattr(ctx, "tray_actions", []) if ctx is not None and ctx.has(*a.needs)}
        return [a for a in QUICK_ACTIONS if (a[2] == "page" and a[3] in entries) or (a[2] == "tray" and a[3] in trays)]

    def rebuild_actions(self) -> None:
        wanted = self.available_actions()
        if [a[3] for a in wanted] == list(self.actions) and self.actions_row.count():
            return  # nothing changed (refresh runs after every hello)
        while self.actions_row.count():
            item = self.actions_row.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()
                w.deleteLater()
        self.actions = {}
        for text, icon, kind, target in wanted:
            tile = QuickAction(text, icon)
            tile.clicked.connect(lambda _=False, k=kind, t=target: self.run_action(k, t))
            self.actions_row.addWidget(tile)
            self.actions[target] = tile
        self.actions_row.addStretch(1)
        self.actions_hint.setVisible(not self.actions)

    def run_action(self, kind: str, target: str) -> None:
        shell = self.shell
        if shell is None:
            return
        if kind == "page":
            shell.open_page(target)
            return
        ctx = shell.ctx
        for a in ctx.tray_actions:
            if a.key == target:
                a.callback(ctx)
                return

    # -- launch VRChat (host 1.3.3)
    def launch_vrchat(self) -> None:
        """Hand `steam://rungameid/438100` (profile 0) or `steam://run/438100//--profile=n/` (host 2.0.1) to the system; the button waits until
        VRChat runs (or LAUNCH_WAIT_MS passed)."""
        if self.session.running:
            return
        profile, _label = self.current_profile()
        ok = self.open_url(launch_url(profile))
        if ok is False:  # QDesktopServices: no handler for steam:// (Steam not installed)
            self.launch_note.setText("Could not hand the start to Steam - is Steam installed?")
            self.launch_note.show()
            return
        self.btn_launch.setEnabled(False)
        self.btn_launch.setText("Starting VRChat…")
        self.launch_note.setText("Steam is starting VRChat." if profile <= 0 else f"Steam is starting VRChat (profile {profile}).")
        self.launch_note.show()
        self._launch_timer.start()

    def reset_launch(self) -> None:
        self._launch_timer.stop()
        self.btn_launch.setEnabled(True)
        self.btn_launch.setText("Launch VRChat")
        self.launch_note.hide()

    def _login(self) -> None:
        if self.state.link_url:
            self.open_url(self.state.link_url)

    def _check(self) -> None:
        if self.on_check is not None:
            self.on_check()

    def refresh(self) -> None:
        s = self.state
        self.device_id.setText(s.device_id or "-")
        self.server.setText(s.server.replace("https://", "") or "-")
        self.bot_pill.set(*s.bot_pill())
        me = s.me or {}
        self.me.setText(f"{me.get('name') or '-'}" + (f" (rank {me.get('rank')})" if me.get("rank") not in (None, "", -1) else "") if s.linked else "nobody yet")
        self.btn_login.setVisible(not s.linked or (s.status == "pending" and not s.linked))
        latest = s.latest_host or {}
        self.latest.setText(str(latest.get("version") or "-"))
        self.update_text.setText(s.update or "-")
        self.pkg_pill.set(*s.package_pill())
        self.pkg_text.setText(s.package_text or ("Stage 1: the Neglect features arrive after the DEV owner approved this PC." if s.stage == 1 else ""))
        self.pkg_text.setVisible(bool(self.pkg_text.text()))
        rights = sorted(k for k, v in (s.rights or {}).items() if v)
        self.rights.setText(("Rights: " + ", ".join(rights)) if rights else "")
        self.rights.setVisible(bool(rights))
        if self.shell is not None:
            self.rebuild_actions()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.refresh_session()
        self.refresh_log()

    def refresh_session(self) -> None:
        if not self.isVisible() and self.vrc_world.text():
            return  # host 1.3.1: hidden = nothing to draw (it ran for every gamelog / join / leave event); showEvent catches up
        ses = self.session
        self.btn_launch.setVisible(not ses.running)
        self.refresh_profile()
        if ses.running and self._launch_timer.isActive():
            self.reset_launch()
        if ses.in_room():
            self.vrc_pill.set("in a world", "ok")
        elif ses.running:
            self.vrc_pill.set("running", "info")
        else:
            self.vrc_pill.set("not running", "plain")
        self.vrc_world.setText(ses.world or ("-" if not ses.instance else ses.instance))
        self.vrc_access.setText(ses.access_word() if ses.in_room() else "-")
        self.vrc_players.setText(str(len(ses.players)) if ses.in_room() else "-")
        self.vrc_time.setText(ses.duration() if ses.in_room() else "-")

    def clear_log(self) -> None:
        self._cleared_at = self._last_log
        self.log.setPlainText("")

    def refresh_log(self) -> None:
        if self.log_file is None or (not self.isVisible() and self._last_log):
            return
        try:
            st = Path(self.log_file).stat()
            stamp = (st.st_size, st.st_mtime_ns)
        except OSError:
            stamp = None
        if stamp is not None and stamp == getattr(self, "_log_stamp", None):
            return  # host 1.3.1: the file did not change - no need to read it again (every 2 s)
        self._log_stamp = stamp
        text = "".join(tail_lines(self.log_file))
        if text != self._last_log:
            self._last_log = text
            shown = text[len(self._cleared_at):] if self._cleared_at and text.startswith(self._cleared_at) else ("" if text == self._cleared_at else text)
            self.log.setPlainText(shown)
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())


def labelled(text: str, widget: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lab = QLabel(text)
    lab.setProperty("role", "muted")
    lay.addWidget(lab)
    lay.addWidget(widget, 1, Qt.AlignmentFlag.AlignRight)
    return w


__all__ = [
    "ACCESS_WORDS", "LAUNCH_LABEL_KEY", "LAUNCH_PROFILE_KEY", "LAUNCH_WAIT_MS", "QUICK_ACTIONS", "VRCHAT_APP_ID", "VRCHAT_LAUNCH_URL", "HostState",
    "QuickAction", "SessionInfo", "StatusPage", "labelled", "launch_profile", "launch_profile_text", "launch_url", "tail_lines",
]

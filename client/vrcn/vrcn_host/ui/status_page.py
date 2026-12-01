"""vrcn_host.ui.status_page - the one page stage 1 has: this device (id, link, approval), the bot connection, the host update, the package, and the
tail of the log. Reads a `HostState` (vrcn_host.main) and refreshes on `Bus.bot_status / package_state / rights_changed` and on a 2 s timer for the log."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from vrcn_host.contracts import Bus
from vrcn_host.ui.widgets import Card, Pill, button, label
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


class StatusPage(QWidget):
    def __init__(self, state: HostState, bus: Bus | None = None, log_file: Path | None = None, on_check: Callable[[], None] | None = None,
                 open_url: Callable[[str], object] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.state, self.log_file, self.on_check = state, log_file, on_check
        self.open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(label("Status", "h1"))
        head.addStretch(1)
        self.version_pill = Pill(f"host {HOST_VERSION} · contract {CONTRACTS_VERSION}", "plain")
        head.addWidget(self.version_pill)
        lay.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(14)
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
        self.btn_check = button("Check now", "", self._check)
        self.card_update.add(self.btn_check)
        grid.addWidget(self.card_update, 0, 1)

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
        self.rights = label("", "muted")
        self.rights.setWordWrap(True)
        self.card_pkg.add(self.rights)
        grid.addWidget(self.card_pkg, 1, 0, 1, 2)

        self.card_log = Card("Log")
        self.log = QPlainTextEdit()
        self.log.setObjectName("logtail")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(180)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.card_log.add(self.log)
        lay.addWidget(self.card_log, 1)
        self.note = label("VRCN is a third-party client for VRChat (REST + pipeline with its own User-Agent, like VRCX). Keep the rates low and do not automate "
                          "your personal account: the risk is carried by the account that is logged in.", "muted")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        if bus is not None:
            bus.bot_status.connect(lambda _v: self.refresh())
            bus.package_state.connect(lambda _s, _t: self.refresh())
            bus.rights_changed.connect(lambda _r: self.refresh())
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh_log)
        self.timer.start()
        self._last_log = ""
        self.refresh()
        self.refresh_log()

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
        rights = sorted(k for k, v in (s.rights or {}).items() if v)
        self.rights.setText(("Rights: " + ", ".join(rights)) if rights else "")
        self.rights.setVisible(bool(rights))

    def refresh_log(self) -> None:
        if self.log_file is None or (not self.isVisible() and self._last_log):
            return
        text = "".join(tail_lines(self.log_file))
        if text != self._last_log:
            self._last_log = text
            self.log.setPlainText(text)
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


__all__ = ["HostState", "StatusPage", "labelled", "tail_lines"]

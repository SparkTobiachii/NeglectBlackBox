"""vrcn_host.ui.shell - the main window: left navigation (groups Personal / Neglect / Tools from `ctx.visible_nav()`, the host's Status entry on top),
a QStackedWidget in the middle with lazily built pages, a right column (the host owns a placeholder; packages add panels with
`register_right_panel`), the status bar with its five lamps, and toasts from `Bus.alert`.

`rebuild()` after every rights change: entries whose `needs` the device lacks disappear (an open page falls back to Status). The last open page is
remembered in the settings (`host.last_page`). Page factories run once; a factory that raises gives an error page and a toast instead of a crash."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from vrcn_host.contracts import AppContext, NavEntry, RightPanel
from vrcn_host.ui.frame import FramelessWindow
from vrcn_host.ui.statusbar import StatusBar
from vrcn_host.ui.widgets import NavRail, SectionHeader, ToastHost, label

log = logging.getLogger("vrcn.shell")
STATUS_KEY = "status"
SETTINGS_KEY = "settings"


def _px(theme, name: str, default: int) -> int:
    try:
        return int(str(getattr(theme, "qt_tokens", {}).get(name, default)).rstrip("px"))
    except ValueError:
        return default


class ErrorPage(QWidget):
    def __init__(self, key: str, error: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.addWidget(label(f"{key} could not be opened", "h2"))
        text = label(error, "danger")
        text.setWordWrap(True)
        lay.addWidget(text)
        lay.addStretch(1)


class MainWindow(FramelessWindow):
    def __init__(self, ctx: AppContext, status_page: QWidget | None = None, logo: str = "", title: str = "VRCN"):
        super().__init__(title, logo)
        self.ctx = ctx
        self.pages: dict[str, QWidget] = {}
        self.entries: dict[str, NavEntry] = {}
        self.panels: dict[str, QWidget] = {}
        self.current_key = ""
        self.on_quit: Callable[[], None] | None = None
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        lay.addLayout(middle, 1)
        self.nav = NavRail(self.content)
        self.nav.setFixedWidth(_px(ctx.theme, "nav_width", 220))
        self.nav.selected.connect(self.open_page)
        middle.addWidget(self.nav)
        self.stack = QStackedWidget(self.content)
        middle.addWidget(self.stack, 1)
        self.right = QFrame(self.content)
        self.right.setObjectName("right")
        self.right.setFixedWidth(_px(ctx.theme, "right_width", 300))
        right_scroll = QScrollArea(self.right)
        right_scroll.setWidgetResizable(True)
        right_inner = QWidget()
        self.right_layout = QVBoxLayout(right_inner)
        self.right_layout.setContentsMargins(0, 8, 0, 8)
        self.right_layout.setSpacing(4)
        self.right_layout.addStretch(1)
        right_scroll.setWidget(right_inner)
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(right_scroll)
        middle.addWidget(self.right)
        self.placeholder = label("The right column fills up once the Neglect package is loaded: friends online, alerts.", "muted")
        self.placeholder.setWordWrap(True)
        self.placeholder.setContentsMargins(14, 10, 14, 10)
        self.right_layout.insertWidget(0, self.placeholder)
        self.statusbar = StatusBar(ctx.bus, self.content)
        lay.addWidget(self.statusbar)
        self.toasts = ToastHost(self.stack)
        ctx.bus.alert.connect(self.toasts.alert)
        ctx.bus.rights_changed.connect(lambda _r: self.rebuild())
        self.nav.add_fixed(STATUS_KEY, "Status", top=True)
        self.nav.add_fixed(SETTINGS_KEY, "Settings", top=False)
        self.settings_dialog = None
        if status_page is not None:
            self.pages[STATUS_KEY] = status_page
            self.stack.addWidget(status_page)
        self.rebuild()
        self.resize(1180, 760)

    # -- navigation
    def rebuild(self) -> None:
        """Nav + right column from the context (after rights changed or a package registered its entries)."""
        visible = self.ctx.visible_nav()
        self.entries = {e.key: e for e in visible}
        rows = []
        for e in visible:
            badge = ""
            if e.badge is not None:
                try:
                    badge = str(e.badge(self.ctx) or "")
                except Exception:
                    log.debug("badge of %s failed", e.key, exc_info=True)
            rows.append((e.group, e.key, e.label, badge))
        self.nav.set_entries(rows)
        if self.current_key and self.current_key != STATUS_KEY and self.current_key not in self.entries:
            self.open_page(STATUS_KEY)
        elif self.current_key:
            self.nav.select(self.current_key)
        self.rebuild_right()

    def visible_panels(self) -> list[RightPanel]:
        return sorted((p for p in self.ctx.right_panels if self.ctx.has(*p.needs)), key=lambda p: (p.order, p.key))

    def rebuild_right(self) -> None:
        panels = self.visible_panels()
        wanted = {p.key for p in panels}
        for key, w in list(self.panels.items()):
            w.setVisible(key in wanted)
        for p in panels:
            if p.key not in self.panels:
                try:
                    w = p.factory(self.ctx)
                except Exception as e:
                    log.warning("right panel %s failed", p.key, exc_info=True)
                    w = ErrorPage(p.label, f"{type(e).__name__}: {e}")
                box = QWidget()
                bl = QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(0)
                bl.addWidget(SectionHeader(p.label))
                bl.addWidget(w)
                self.panels[p.key] = box
                self.right_layout.insertWidget(self.right_layout.count() - 1, box)
        self.placeholder.setVisible(not panels)

    def open_settings(self, key: str = "") -> QWidget:
        """The Settings dialog (one tab per `ctx.settings_pages` entry the rights allow + General); modal, saves the settings when it closes."""
        from vrcn_host.ui.settings_dialog import SettingsDialog

        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(self.ctx, self)
        else:
            self.settings_dialog.rebuild()
        if key:
            self.settings_dialog.open_key(key)
        self.nav.select(self.current_key or STATUS_KEY)
        self.settings_dialog.open()
        return self.settings_dialog

    def open_page(self, key: str) -> QWidget | None:
        if key == SETTINGS_KEY:
            self.open_settings()
            return None
        if key != STATUS_KEY and key not in self.entries:
            key = STATUS_KEY
        page = self.pages.get(key)
        if page is None:
            entry = self.entries.get(key)
            if entry is None:
                return None
            try:
                page = entry.factory(self.ctx)
                if not isinstance(page, QWidget):
                    raise TypeError(f"factory returned {type(page).__name__}, not a QWidget")
            except Exception as e:
                log.warning("page %s failed to build", key, exc_info=True)
                page = ErrorPage(entry.label, f"{type(e).__name__}: {e}")
                self.toasts.show_toast(f"{entry.label} could not be opened", f"{type(e).__name__}: {e}", "danger")
            self.pages[key] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.current_key = key
        self.nav.select(key)
        try:
            self.ctx.settings.set("host.last_page", key)
        except Exception:
            log.debug("last page not remembered", exc_info=True)
        return page

    def restore_page(self) -> None:
        key = str(self.ctx.settings.get("host.last_page", STATUS_KEY) or STATUS_KEY)
        self.open_page(key if key in self.entries or key == STATUS_KEY else STATUS_KEY)

    def page_keys(self) -> list[str]:
        return [STATUS_KEY, *self.entries]  # the Settings entry opens a dialog, not a page

    # -- window
    def toggle_visible(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def apply_theme(self) -> None:
        from PySide6.QtWidgets import QApplication

        inst = QApplication.instance()
        if inst is not None and hasattr(inst, "setStyleSheet"):
            inst.setStyleSheet(self.ctx.theme.qss())  # type: ignore[attr-defined]

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.toasts.relayout()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self.hide_on_close:
            self.hide()
            return
        super().keyPressEvent(e)


def status_label(text: str) -> QLabel:
    return label(text, "muted")


__all__ = ["SETTINGS_KEY", "STATUS_KEY", "ErrorPage", "MainWindow", "status_label"]

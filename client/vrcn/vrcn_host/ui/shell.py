"""vrcn_host.ui.shell - the main window in the Discord-like layout: the sidebar (brand header, groups Personal / Neglect / Tools from
`ctx.visible_nav()` with tinted icons + badges, the host's Status entry on top, the account chip + settings gear in the footer), a QStackedWidget in the
middle with lazily built pages, a right column (the host owns a placeholder; packages add panels with `register_right_panel`; section headers in caps
like Discord's member list), the status bar with its five dots, and toasts from `Bus.alert`.

`rebuild()` after every rights change: entries whose `needs` the device lacks disappear (an open page falls back to Status). The last open page is
remembered in the settings (`host.last_page`). Page factories run once; a factory that raises gives an error page and a toast instead of a crash.

Theme: `MainWindow` listens to `Bus.theme_changed` (`on_theme`): nav / right widths, wallpaper, icon tints follow. `apply_theme()` re-applies the
whole theme to the application (`ctx.theme.apply(app, ctx.bus)`).

Host 1.2.0 redesign: the sidebar is a 64 px glass icon rail that floats open on hover over a fixed spacer (pages never reflow); its grouping comes from
`nav_layout.resolve()` (the host's own groups Social / Instance / Groups / Media / In-game / Tools / System mapped by entry KEY - `NavEntry.group` is
untouched), editable by the sidebar editor (right click "Edit sidebar…", Settings > Sidebar; `nav.layout`, folded groups `nav.collapsed`). The right
column is glass, can be hidden with the title bar button (`host.right_visible`), and wraps every panel in a foldable `RightSection`
(`host.right_folded`); a panel with a `count_changed(int)` signal shows its count in the header, a panel with `vrcn_headless = True` (or the key
"account") is shown without a header (the profile head).

Account chip: `MainWindow.set_account(name, status, pixmap=None)`; the window also publishes it Bus-free as `ctx.set_account` (a plain attribute on the
AppContext instance, NOT part of the frozen contract) so the accounts package may call `getattr(ctx, "set_account", None)` when the active account changes."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from vrcn_host.contracts import AppContext, NavEntry, RightPanel
from vrcn_host.theme import Theme
from vrcn_host.ui import nav_layout
from vrcn_host.ui.frame import FramelessWindow, GlassFrame
from vrcn_host.ui.statusbar import StatusBar
from vrcn_host.ui.widgets import IconButton, NavRail, RightSection, ToastHost, label

log = logging.getLogger("vrcn.shell")
STATUS_KEY = "status"
SETTINGS_KEY = "settings"
WINDOW_KEY = "host.window"  # host 1.3.4: {x, y, w, h, maximized} of the last window (MainWindow.save_window / restore_window)
MODE_KEY = "theme.toggle"  # the footer entry that switches dark <-> light (host 1.3.0)


def _px(theme, name: str, default: int) -> int:
    metric = getattr(theme, "metric", None)
    if callable(metric):
        try:
            return int(metric(name, default)) or default
        except Exception:
            return default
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
    def __init__(self, ctx: AppContext, status_page: QWidget | None = None, logo: str = "", title: str = "Nebula"):
        theme = ctx.theme if isinstance(ctx.theme, Theme) else None
        super().__init__(title, logo, theme=theme)
        self.ctx = ctx
        self.pages: dict[str, QWidget] = {}
        self.entries: dict[str, NavEntry] = {}
        self.panels: dict[str, QWidget] = {}
        self.current_key = ""
        self.on_quit: Callable[[], None] | None = None
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # host 1.3.1: the middle (sidebar spacer, pages, right column) is one view of `views`; the settings are the other (Discord style)
        self.views = QStackedWidget(self.content)
        self.views.setObjectName("views")
        self.main_view = QWidget(self.views)
        self.main_view.setObjectName("mainView")
        self.views.addWidget(self.main_view)
        lay.addWidget(self.views, 1)
        middle = QHBoxLayout(self.main_view)
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        self.rail_space = QWidget(self.main_view)
        self.rail_space.setFixedWidth(NavRail.COLLAPSED)  # follows the sidebar mode (set_nav_mode)
        self.rail_space.installEventFilter(self)
        middle.addWidget(self.rail_space)
        self.stack = QStackedWidget(self.main_view)
        self.stack.setObjectName("pages")
        self.stack.setContentsMargins(12, 4, 8, 0)  # host 1.2.0: one gap to the rail / right column for every page (some pages have no own margin)
        middle.addWidget(self.stack, 1)
        self.nav = NavRail(self.content, theme=theme, brand=title, logo=logo)
        self.nav.timing = lambda: str(ctx.settings.get("nav.hover_delay", "fast") or "fast")
        self.nav.folded = {str(g) for g in (ctx.settings.get("nav.collapsed", []) or []) if isinstance(g, str)}
        self.nav.selected.connect(self.open_page)
        self.nav.folded_changed.connect(lambda names: ctx.settings.set("nav.collapsed", list(names)))
        self.nav.edit_requested.connect(self.open_sidebar_editor)
        self.nav.reset_requested.connect(self.reset_sidebar)
        self.nav.set_mode(str(ctx.settings.get("nav.mode", "expanded") or "expanded"))
        self.rail_space.setFixedWidth(self.nav.docked_width())
        on_change = getattr(ctx.settings, "on_change", None)
        if callable(on_change):  # the Appearance page / Settings > Sidebar change nav.mode live
            on_change("nav.mode", lambda _k, v: ctx.call_ui(lambda: self.set_nav_mode(str(v or "expanded"), save=False)))
        self.right = GlassFrame(self.main_view, edges="l", theme=theme)
        self.right.setObjectName("right")
        self.right.setFixedWidth(_px(ctx.theme, "right_width", 280))
        right_scroll = QScrollArea(self.right)
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_inner = QWidget()
        self.right_layout = QVBoxLayout(right_inner)
        self.right_layout.setContentsMargins(0, 4, 0, 8)
        self.right_layout.setSpacing(4)
        self.right_layout.addStretch(1)
        right_scroll.setWidget(right_inner)
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(right_scroll)
        middle.addWidget(self.right)
        self.right.setVisible(bool(ctx.settings.get("host.right_visible", True)))
        self.right_toggle = IconButton("panel-right", "Show / hide the right column", self.titlebar, theme, "text2")
        self.right_toggle.setObjectName("winbtn")
        self.right_toggle.setProperty("tone", "toggle")
        self.right_toggle.clicked.connect(lambda _=False: self.set_right_visible(not self.right.isVisible()))
        self.titlebar.extra.addWidget(self.right_toggle)
        self.placeholder = label("The right column fills up once the Neglect package is loaded: friends online, alerts.", "muted")
        self.placeholder.setWordWrap(True)
        self.placeholder.setContentsMargins(16, 12, 16, 12)
        self.right_layout.insertWidget(0, self.placeholder)
        self.statusbar = StatusBar(ctx.bus, self.content, theme)
        lay.addWidget(self.statusbar)
        self.toasts = ToastHost(self.stack)
        ctx.bus.alert.connect(self.toasts.alert)
        ctx.bus.rights_changed.connect(lambda _r: self.rebuild())
        ctx.bus.theme_changed.connect(self.on_theme)
        self.nav.add_fixed(STATUS_KEY, "Status", top=True, icon="home")
        self.mode_item = self.nav.add_fixed(MODE_KEY, "Light mode", top=False, icon="sun")
        self.nav.add_fixed(SETTINGS_KEY, "Settings", top=False, icon="settings")
        self._sync_mode_item()
        self.sidebar_dialog = None
        self.nav.account.clicked.connect(lambda: self.open_settings("accounts"))
        self.settings_dialog = None
        if status_page is not None:
            self.pages[STATUS_KEY] = status_page
            self.stack.addWidget(status_page)
            set_shell = getattr(status_page, "set_shell", None)
            if callable(set_shell):
                self._status_hook = set_shell
        try:
            ctx.set_account = self.set_account  # type: ignore[attr-defined]  # Bus-free hook for the accounts package (not a contract field)
        except Exception:
            log.debug("ctx.set_account hook not set", exc_info=True)
        self.rebuild()
        if theme is not None:
            self.root.set_wallpaper(theme.semantic)
        self.resize(1180, 760)
        self.restore_window()

    # -- navigation
    def rebuild(self) -> None:
        """Nav + right column from the context (after rights changed or a package registered its entries)."""
        visible = self.ctx.visible_nav()
        self.entries = {e.key: e for e in visible}
        rows = []
        for group, keys in self.nav_groups():
            for key in keys:
                e = self.entries[key]
                badge = ""
                if e.badge is not None:
                    try:
                        badge = str(e.badge(self.ctx) or "")
                    except Exception:
                        log.debug("badge of %s failed", e.key, exc_info=True)
                rows.append((group, e.key, e.label, badge, e.icon))
        self.nav.set_entries(rows)
        self._place_rail()
        hook = getattr(self, "_status_hook", None)
        if hook is not None:  # the Status page's quick actions follow the entries
            hook(self)
        if self.current_key and self.current_key != STATUS_KEY and self.current_key not in self.entries:
            self.open_page(STATUS_KEY)
        elif self.current_key:
            self.nav.select(self.current_key)
        self.rebuild_right()

    def nav_groups(self) -> list[tuple[str, list[str]]]:
        """The rail's groups in display order (`nav_layout.resolve` over the visible entries and the stored `nav.layout`)."""
        return nav_layout.resolve([(e.key, e.group) for e in self.entries.values()], self.ctx.settings.get("nav.layout"))

    def page_order(self) -> list[str]:
        """The page keys in the order the rail shows them (Status first)."""
        return [STATUS_KEY, *(k for _g, keys in self.nav_groups() for k in keys)]

    def apply_nav_layout(self, _layout=None) -> None:
        """After the sidebar editor changed `nav.layout`: rebuild the rail (the open page stays)."""
        self.rebuild()

    def open_sidebar_editor(self) -> QWidget:
        from vrcn_host.ui.sidebar_editor import SidebarDialog

        if self.sidebar_dialog is None:
            self.sidebar_dialog = SidebarDialog(self.ctx, self, self.apply_nav_layout)
        else:
            self.sidebar_dialog.editor.load()
        self.nav.set_expanded(False, animate=False)
        self.sidebar_dialog.open()
        return self.sidebar_dialog

    def reset_sidebar(self) -> None:
        self.ctx.settings.set("nav.layout", None)
        self.ctx.settings.set("nav.collapsed", [])
        self.nav.folded = set()
        self.rebuild()

    def set_nav_mode(self, mode: str, save: bool = True) -> None:
        """Sidebar mode expanded / compact / icon (host 1.3.0): the rail and the space the page leaves for it."""
        self.nav.set_mode(mode)
        self.rail_space.setFixedWidth(self.nav.docked_width())
        if save:
            self.ctx.settings.set("nav.mode", self.nav.mode)
        self._place_rail()
        self.rebuild_right()

    def toggle_theme_mode(self) -> None:
        """The footer's sun / moon: dark <-> light (the base theme's twin), saved and applied live."""
        from PySide6.QtWidgets import QApplication

        theme = self.ctx.theme
        if not isinstance(theme, Theme):
            return
        theme.set_mode("light" if theme.is_dark else "dark")
        theme.save(self.ctx.settings)
        theme.apply(QApplication.instance(), self.ctx.bus)

    def _sync_mode_item(self) -> None:
        theme = self.ctx.theme
        dark = theme.is_dark if isinstance(theme, Theme) else True
        self.mode_item.setText("Light mode" if dark else "Dark mode")
        self.mode_item.icon_name = "sun" if dark else "moon"
        self.mode_item.update()

    def set_right_visible(self, on: bool) -> None:
        self.right.setVisible(on)
        self.right_toggle.set_icon("panel-right", "text" if on else "text3")
        try:
            self.ctx.settings.set("host.right_visible", bool(on))
        except Exception:
            log.debug("right column state not remembered", exc_info=True)

    def _place_rail(self) -> None:
        from PySide6.QtCore import QPoint, QRect

        g = QRect(self.rail_space.mapTo(self.content, QPoint(0, 0)), self.rail_space.size())  # the spacer lives in the main view (host 1.3.1)
        if self.nav.mode != "icon":
            width = self.nav.docked_width()
        else:
            width = self.nav.width() if self.nav.progress > 0 else NavRail.COLLAPSED
        self.nav.setGeometry(g.x(), g.y(), width, g.height())
        self.nav.raise_()

    def eventFilter(self, obj: QObject, e: QEvent) -> bool:
        if obj is self.rail_space and e.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            self._place_rail()
        return super().eventFilter(obj, e)

    def refresh_badges(self) -> None:
        """Re-evaluate every `badge(ctx)` without rebuilding the nav."""
        for key, e in self.entries.items():
            btn = self.nav.buttons.get(key)
            if btn is None or e.badge is None:
                continue
            try:
                btn.set_badge(str(e.badge(self.ctx) or ""))
            except Exception:
                log.debug("badge of %s failed", key, exc_info=True)

    def visible_panels(self) -> list[RightPanel]:
        """The right column's panels the rights allow; the "account" head only in the icon-only sidebar (expanded / compact show the profile on
        top of the sidebar, host 1.3.0)."""
        docked = getattr(self.nav, "mode", "icon") != "icon"
        return sorted((p for p in self.ctx.right_panels if self.ctx.has(*p.needs) and not (docked and p.key == "account")), key=lambda p: (p.order, p.key))

    def rebuild_right(self) -> None:
        panels = self.visible_panels()
        wanted = {p.key for p in panels}
        for key, w in list(self.panels.items()):
            w.setVisible(key in wanted)
        folded = {str(k) for k in (self.ctx.settings.get("host.right_folded", []) or []) if isinstance(k, str)}
        for p in panels:
            if p.key not in self.panels:
                try:
                    w = p.factory(self.ctx)
                except Exception as e:
                    log.warning("right panel %s failed", p.key, exc_info=True)
                    w = ErrorPage(p.label, f"{type(e).__name__}: {e}")
                headless = p.key == "account" or bool(getattr(w, "vrcn_headless", False))
                box = RightSection(p.key, p.label, w, theme=self.ctx.theme if isinstance(self.ctx.theme, Theme) else None, headless=headless)
                box.bind_theme(self.ctx)
                sig = getattr(w, "count_changed", None)
                if sig is not None and hasattr(sig, "connect"):
                    sig.connect(box.set_count)
                    count = getattr(w, "count", None)
                    if callable(count):
                        try:
                            box.set_count(int(count()))
                        except (TypeError, ValueError):
                            pass
                if p.key in folded and not headless:
                    box.set_folded(True)
                box.toggled.connect(self._right_folded)
                self.panels[p.key] = box
                self.right_layout.insertWidget(self.right_layout.count() - 1, box)
        self.placeholder.setVisible(not panels)

    def _right_folded(self, _key: str, _folded: bool) -> None:
        names = [k for k, box in self.panels.items() if isinstance(box, RightSection) and box.folded]
        try:
            self.ctx.settings.set("host.right_folded", names)
        except Exception:
            log.debug("right column folds not remembered", exc_info=True)

    def open_settings(self, key: str = "") -> QWidget:
        """The Settings (one entry per `ctx.settings_pages` entry the rights allow + General + Sidebar). Host 1.3.1: shown IN this window like
        Discord - the settings view replaces sidebar, page and right column until it is closed (X, Esc, "Back to Nebula"); saved when it closes."""
        from vrcn_host.ui.settings_dialog import SettingsView

        if self.settings_dialog is None:
            self.settings_dialog = SettingsView(self.ctx, self.views, shell=self)
            self.settings_dialog.closed.connect(self.close_settings)
            self.views.addWidget(self.settings_dialog)
        else:
            self.settings_dialog.rebuild()
        if key:
            self.settings_dialog.open_key(key)
        self.nav.select(self.current_key or STATUS_KEY)
        self.nav.hide()  # the floating sidebar is a child of `content`, not of the main view
        self.views.setCurrentWidget(self.settings_dialog)
        self.settings_dialog.setFocus(Qt.FocusReason.OtherFocusReason)
        return self.settings_dialog

    def settings_open(self) -> bool:
        return self.settings_dialog is not None and self.views.currentWidget() is self.settings_dialog

    def close_settings(self) -> None:
        """Back from the settings to the app (the page that was open stays)."""
        self.views.setCurrentWidget(self.main_view)
        self.nav.show()
        self.nav.raise_()
        self._place_rail()

    def open_page(self, key: str) -> QWidget | None:
        if key == SETTINGS_KEY:
            self.open_settings()
            return None
        if key == MODE_KEY:
            self.toggle_theme_mode()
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
        return [STATUS_KEY, *self.entries]  # the Settings entry opens the settings view, not a page (package order; `page_order()` = rail order)

    # -- account chip
    def set_account(self, name: str, status: str = "", pixmap: QPixmap | None = None) -> None:
        """The footer chip: display name, a presence word (+ optional text, e.g. "online - in Blackbox Lounge"), an avatar pixmap."""
        self.nav.set_account(name, status, pixmap)

    # -- window
    def toggle_visible(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def show_and_raise(self) -> None:
        """Show the window the way it was (host 1.3.4): maximised stays maximised after the hotkey / tray hid it or it was minimised (it always
        came back as a normal window before)."""
        if self.restore_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def window_record(self) -> dict:
        """Size + place of the normal (not maximised) window and whether it was maximised: `host.window` in the settings."""
        g = self.normalGeometry() if self.isMaximized() or self.isMinimized() else self.geometry()
        return {"x": g.x(), "y": g.y(), "w": g.width(), "h": g.height(), "maximized": bool(self.restore_maximized)}

    def save_window(self) -> None:
        try:
            rec = self.window_record()
            if rec["w"] > 0 and rec["h"] > 0 and rec != self.ctx.settings.get(WINDOW_KEY):
                self.ctx.settings.set(WINDOW_KEY, rec)
        except Exception:
            log.debug("could not remember the window", exc_info=True)

    def restore_window(self) -> None:
        """The size / place of the last run (only when it is still on a screen) and its maximised state, used by the next `show_and_raise`."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication

        rec = self.ctx.settings.get(WINDOW_KEY)
        if not isinstance(rec, dict):
            return
        try:
            rect = QRect(int(rec["x"]), int(rec["y"]), max(int(rec["w"]), self.minimumWidth()), max(int(rec["h"]), self.minimumHeight()))
        except (KeyError, TypeError, ValueError):
            return
        if any(s.availableGeometry().intersected(rect).width() >= 100 and s.availableGeometry().intersected(rect).height() >= 100
               for s in QGuiApplication.screens()):  # a monitor that is gone now: keep the default place
            self.setGeometry(rect)
        self.restore_maximized = bool(rec.get("maximized"))

    def hideEvent(self, e) -> None:
        self.save_window()
        super().hideEvent(e)

    def apply_theme(self) -> None:
        """Re-apply the whole theme (palette, stylesheet, repolish, Bus) - after a package added QSS templates or the user changed the theme."""
        from PySide6.QtWidgets import QApplication

        inst = QApplication.instance()
        theme = self.ctx.theme
        apply = getattr(theme, "apply", None)
        if callable(apply):
            apply(inst, self.ctx.bus)
        elif inst is not None and hasattr(inst, "setStyleSheet"):
            inst.setStyleSheet(theme.qss())  # type: ignore[attr-defined]

    def on_theme(self, tokens: dict) -> None:
        self.right.setFixedWidth(_px(self.ctx.theme, "right_width", 280))
        self.nav.on_theme(tokens)
        self.rail_space.setFixedWidth(self.nav.docked_width())
        self._sync_mode_item()
        self.right_toggle.on_theme(tokens)
        self.titlebar.retint()
        theme = self.ctx.theme
        self.root.set_wallpaper(theme.semantic if isinstance(theme, Theme) else tokens)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.toasts.relayout()
        self._place_rail()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self.settings_open():
            self.settings_dialog.reject()  # type: ignore[union-attr]
            return
        if e.key() == Qt.Key.Key_Escape and self.hide_on_close:
            self.hide()
            return
        super().keyPressEvent(e)


def status_label(text: str) -> QLabel:
    return label(text, "muted")


__all__ = ["MODE_KEY", "SETTINGS_KEY", "STATUS_KEY", "ErrorPage", "MainWindow", "status_label"]

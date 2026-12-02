"""vrcn_host.tray - the system tray icon: show / hide the window, the package's tray actions (`ctx.tray_actions`, filtered by rights), quit.
Without a tray (offscreen, some Linux desktops) `Tray.available` is False and the window simply stays visible."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

log = logging.getLogger("vrcn.tray")


class Tray:
    def __init__(self, ctx, icon_path: str, on_toggle: Callable[[], None], on_quit: Callable[[], None], parent: QWidget | None = None):
        self.ctx, self.on_toggle, self.on_quit = ctx, on_toggle, on_quit
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.icon = QSystemTrayIcon(QIcon(icon_path) if icon_path else QIcon(), parent)
        self.icon.setToolTip("Nebula")
        self.menu = QMenu(parent)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.rebuild()
        if self.available:
            self.icon.show()

    def rebuild(self) -> None:
        """The menu: Show / hide, the package's actions the rights allow, Quit."""
        self.menu.clear()
        show = QAction("Show / hide Nebula", self.menu)
        show.triggered.connect(lambda _=False: self.on_toggle())
        self.menu.addAction(show)
        actions = sorted((a for a in self.ctx.tray_actions if self.ctx.has(*a.needs)), key=lambda a: (a.order, a.key))
        if actions:
            self.menu.addSeparator()
            for a in actions:
                act = QAction(a.label, self.menu)
                act.triggered.connect(lambda _=False, cb=a.callback: self._run(cb))
                self.menu.addAction(act)
        self.menu.addSeparator()
        quit_ = QAction("Quit Nebula", self.menu)
        quit_.triggered.connect(lambda _=False: self.on_quit())
        self.menu.addAction(quit_)

    def _run(self, cb) -> None:
        try:
            cb(self.ctx)
        except Exception:
            log.warning("tray action failed", exc_info=True)

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.on_toggle()

    def message(self, title: str, text: str, ms: int = 5000) -> None:
        if self.available:
            self.icon.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, ms)

    def labels(self) -> list[str]:
        return [a.text() for a in self.menu.actions() if not a.isSeparator()]

    def hide(self) -> None:
        self.icon.hide()


__all__ = ["Tray"]

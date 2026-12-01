"""vrcn_host.ui.wheel_guard - the mouse wheel never changes a value by accident (host 1.3.1, REDESIGN_PLAN step 3, owner fix 2).

Owner report (Windows): scrolling a page with the wheel changed dropdowns, sliders and number fields that slid under the mouse pointer. Now, for the
whole program (every page, the settings dialog, the package's pages - one application-wide event filter, nothing per page):

- dropdowns (QComboBox), number / date fields (QAbstractSpinBox), sliders and dials (QAbstractSlider, NOT scroll bars) and tab bars react to the
  wheel ONLY while they have the keyboard focus AND got it from the user: a click, Tab / Shift+Tab or a shortcut (`USER_REASONS`). The focus Qt
  hands out by itself (the first field of a window that opens, a programmatic setFocus) does not count; coming back to the window or closing the
  dropdown's list keeps what was there (property `vrcnWheelOk` on the focus widget, set on FocusIn and on a click into the focused field);
- otherwise the wheel scrolls the page: the event goes to the nearest scroll area around the widget that can still scroll (inner first, then the
  outer ones); when none can, it is left to Qt's normal propagation;
- the wheel no longer GIVES focus: a guarded widget with the focus policy WheelFocus gets StrongFocus when it is polished (click / Tab still work).

`install(app)` once after the QApplication exists (`main.run`); `WheelGuard.guarded(widget)` / `scroll_targets(widget)` are pure helpers (tests)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QScrollBar,
    QTabBar,
    QWidget,
)

GUARDED: tuple[type, ...] = (QComboBox, QAbstractSpinBox, QAbstractSlider, QTabBar)
_WHEEL = QEvent.Type.Wheel
_POLISH = QEvent.Type.Polish
_FOCUS_IN = QEvent.Type.FocusIn
_PRESS = QEvent.Type.MouseButtonPress
PROP = "vrcnWheelOk"
USER_REASONS = (Qt.FocusReason.MouseFocusReason, Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
KEEP_REASONS = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)


class WheelGuard(QObject):
    """The application event filter. Counts what it did (`redirected`, `blocked`) for the tests."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.redirected = 0
        self.blocked = 0

    @staticmethod
    def guarded(obj: object) -> bool:
        return isinstance(obj, GUARDED) and not isinstance(obj, QScrollBar)

    @staticmethod
    def scroll_targets(widget: QWidget) -> list[QAbstractScrollArea]:
        """The scroll areas around `widget`, innermost first (a combo inside a table cell scrolls the table, then the page)."""
        out: list[QAbstractScrollArea] = []
        w = widget.parentWidget()
        while w is not None:
            if isinstance(w, QAbstractScrollArea):
                out.append(w)
            if w.isWindow():
                break
            w = w.parentWidget()
        return out

    @staticmethod
    def user_focus(widget: QWidget) -> bool:
        """`widget` has the focus and the user gave it (click / Tab / shortcut) - the focus widget may be its line edit (editable combo)."""
        if not widget.hasFocus():
            return False
        fw = QApplication.focusWidget()
        return bool(fw is not None and fw.property(PROP))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        t = event.type()
        if t == _FOCUS_IN:
            reason = event.reason()  # type: ignore[attr-defined]
            if reason in USER_REASONS:
                obj.setProperty(PROP, True)
            elif reason not in KEEP_REASONS:
                obj.setProperty(PROP, False)
            return False
        if t == _PRESS:  # a click on a field that already had Qt's automatic focus (no new FocusIn) counts as the user's focus too
            if self.guarded(obj) or (isinstance(obj, QWidget) and self.guarded(obj.parentWidget())):
                fw = QApplication.focusWidget()
                if fw is not None and isinstance(obj, QWidget) and (fw is obj or fw.isAncestorOf(obj) or obj.isAncestorOf(fw)):
                    fw.setProperty(PROP, True)
            return False
        if t == _POLISH:
            if self.guarded(obj) and isinstance(obj, QWidget) and obj.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            return False
        if t != _WHEEL or not self.guarded(obj) or not isinstance(obj, QWidget) or self.user_focus(obj):
            return False
        assert isinstance(event, QWheelEvent)
        self.blocked += 1
        if self.redirect(obj, event):
            self.redirected += 1
            return True
        event.ignore()  # filtered + not accepted: Qt passes the wheel on to the parents (spontaneous events)
        return True

    def redirect(self, widget: QWidget, event: QWheelEvent) -> bool:
        gpos = event.globalPosition()
        for area in self.scroll_targets(widget):
            vp = area.viewport()
            if vp is None:
                continue
            copy = QWheelEvent(vp.mapFromGlobal(gpos), gpos, event.pixelDelta(), event.angleDelta(), event.buttons(), event.modifiers(),
                               event.phase(), event.inverted(), event.source())
            copy.setAccepted(False)
            QApplication.sendEvent(vp, copy)
            if copy.isAccepted():
                return True
        return False


_GUARD: WheelGuard | None = None


def install(app: QApplication | None = None) -> WheelGuard | None:
    """Install the guard once on the application (idempotent); returns it, None without a QApplication."""
    global _GUARD
    app = app or QApplication.instance()  # type: ignore[assignment]
    if app is None:
        return None
    if _GUARD is None:
        _GUARD = WheelGuard(app)
        app.installEventFilter(_GUARD)
    return _GUARD


__all__ = ["GUARDED", "PROP", "USER_REASONS", "WheelGuard", "install"]

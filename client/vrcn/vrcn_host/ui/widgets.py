"""vrcn_host.ui.widgets - the noir widget kit: Card, Pill, Lamp, SectionHeader, NavRail, Toast / ToastHost. Styled by theme/noir.qss through
objectName + dynamic properties (`role`, `tone`, `level`); `repolish()` after a property change makes Qt re-read the stylesheet."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

TONES = ("plain", "ok", "warn", "danger", "info", "gold")
LAMP_COLOURS = {"ok": "#4ade9d", "warn": "#f5b942", "danger": "#ff4452", "off": "#4a4044", "info": "#7db4ff"}


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def label(text: str = "", role: str = "", parent: QWidget | None = None) -> QLabel:
    w = QLabel(text, parent)
    if role:
        w.setProperty("role", role)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


class Card(QFrame):
    """A rounded card (`QFrame#card`). `tone="glass"` for the gradient variant. `body` is the vertical layout to fill."""

    def __init__(self, title: str = "", parent: QWidget | None = None, tone: str = ""):
        super().__init__(parent)
        self.setObjectName("card")
        if tone:
            self.setProperty("tone", tone)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(8)
        self.header: QLabel | None = None
        if title:
            self.header = label(title, "h2", self)
            self.body.addWidget(self.header)

    def add(self, widget: QWidget) -> QWidget:
        self.body.addWidget(widget)
        return widget

    def add_row(self, name: str, value: str = "", tone: str = "") -> tuple[QLabel, QLabel]:
        """A `name ..... value` row; the value label is returned to update it later."""
        row = QHBoxLayout()
        k = label(name, "muted")
        v = label(value, tone)
        v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(k)
        row.addStretch(1)
        row.addWidget(v)
        self.body.addLayout(row)
        return k, v


class Pill(QLabel):
    """A small rounded tag (`QLabel#pill`) with a tone: plain / ok / warn / danger / info / gold."""

    def __init__(self, text: str = "", tone: str = "plain", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("pill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        self.setProperty("tone", tone if tone in TONES else "plain")
        repolish(self)

    def set(self, text: str, tone: str | None = None) -> None:
        self.setText(text)
        if tone is not None:
            self.set_tone(tone)


class Lamp(QWidget):
    """A lit bead: `state` ok / warn / danger / info / off (painted, 10 px, with a soft halo when lit). `setToolTip` says what it stands for."""

    def __init__(self, state: str = "off", parent: QWidget | None = None, size: int = 10):
        super().__init__(parent)
        self.state = state if state in LAMP_COLOURS else "off"
        self._size = size
        self.setFixedSize(size + 6, size + 6)

    def set_state(self, state: str) -> None:
        state = state if state in LAMP_COLOURS else "off"
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = QColor(LAMP_COLOURS[self.state])
        r = self._size / 2
        cx = cy = self.width() / 2
        if self.state != "off":
            halo = QColor(colour)
            halo.setAlpha(70)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QPoint(int(cx), int(cy)), int(r + 3), int(r + 3))
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(colour)
        p.drawEllipse(QPoint(int(cx), int(cy)), int(r), int(r))
        p.end()


class SectionHeader(QLabel):
    """The small caps-like group title of the navigation and of settings pages (`role="section"`)."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text.upper(), parent)
        self.setProperty("role", "section")


class NavRail(QFrame):
    """The left navigation: groups (Personal / Neglect / Tools) with one checkable button per entry. `set_entries([(group, key, label, badge), ...])`
    rebuilds it, `selected(key)` fires on a click, `select(key)` checks an entry without firing."""

    selected = Signal(str)

    def __init__(self, parent: QWidget | None = None, groups: tuple[str, ...] = ("Personal", "Neglect", "Tools")):
        super().__init__(parent)
        self.setObjectName("nav")
        self.groups = groups
        self.buttons: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 8)
        outer.setSpacing(0)
        self.top = QVBoxLayout()
        self.top.setSpacing(0)
        outer.addLayout(self.top)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        self.list.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        self.bottom = QVBoxLayout()
        outer.addLayout(self.bottom)

    def add_fixed(self, key: str, text: str, top: bool = True) -> QPushButton:
        """A host entry outside the groups (the status page), at the top or the bottom."""
        btn = self._button(key, text)
        (self.top if top else self.bottom).addWidget(btn)
        return btn

    def _button(self, key: str, text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("navitem")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
        self._group.addButton(btn)
        self.buttons[key] = btn
        return btn

    def set_entries(self, entries: list[tuple[str, str, str, str]]) -> None:
        """`entries` = (group, key, label, badge) in display order; group headers appear only for groups that have entries."""
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                if isinstance(w, QPushButton):
                    self._group.removeButton(w)
                w.deleteLater()
        for key in [k for k, b in self.buttons.items() if b.parent() is None or b.parent() is not self]:
            if self.buttons[key].parent() is not self:
                self.buttons.pop(key, None)
        pos = 0
        for group in self.groups:
            rows = [e for e in entries if e[0] == group]
            if not rows:
                continue
            self.list.insertWidget(pos, SectionHeader(group))
            pos += 1
            for _, key, text, badge in rows:
                btn = self._button(key, f"{text}   {badge}" if badge else text)
                self.list.insertWidget(pos, btn)
                pos += 1

    def select(self, key: str) -> bool:
        btn = self.buttons.get(key)
        if btn is None:
            return False
        btn.setChecked(True)
        return True

    def keys(self) -> list[str]:
        return [k for k, b in self.buttons.items() if b.parent() is not None]


class Toast(QFrame):
    """One notification card; `ToastHost` stacks them bottom right and removes them after a few seconds."""

    def __init__(self, title: str, text: str, level: str = "info", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setProperty("level", level if level in ("info", "warn", "danger") else "info")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        t = QLabel(title, self)
        t.setObjectName("toasttitle")
        lay.addWidget(t)
        if text:
            body = QLabel(text, self)
            body.setWordWrap(True)
            lay.addWidget(body)
        self.setMinimumWidth(260)
        self.setMaximumWidth(360)


class ToastHost(QWidget):
    """Lives over the main window's central area; `show_toast(title, text, level, ms)` from the UI thread (the shell connects `Bus.alert` to it)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.toasts: list[Toast] = []
        self.max_visible = 4
        self.history: list[dict] = []

    def show_toast(self, title: str, text: str = "", level: str = "info", ms: int = 6000) -> Toast:
        toast = Toast(title, text, level, self)
        self.toasts.append(toast)
        self.history.append({"title": title, "text": text, "level": level})
        del self.history[:-50]
        while len(self.toasts) > self.max_visible:
            self._drop(self.toasts[0])
        toast.show()
        QTimer.singleShot(ms, lambda t=toast: self._drop(t))
        self.relayout()
        return toast

    def alert(self, payload: dict) -> None:
        """`Bus.alert` payload: {"kind", "level", "title", "text", ...}."""
        if not isinstance(payload, dict):
            return
        level = str(payload.get("level") or "info")
        self.show_toast(str(payload.get("title") or payload.get("kind") or "Alert"), str(payload.get("text") or ""), level, 9000 if level == "danger" else 6000)

    def _drop(self, toast: Toast) -> None:
        if toast in self.toasts:
            self.toasts.remove(toast)
            toast.hide()
            toast.deleteLater()
            self.relayout()

    def relayout(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        y = self.height() - 16
        for toast in reversed(self.toasts):
            toast.adjustSize()
            y -= toast.height()
            toast.move(self.width() - toast.width() - 16, y)
            y -= 8
        self.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.relayout()


def button(text: str, tone: str = "", on_click: Callable[[], None] | None = None, parent: QWidget | None = None) -> QPushButton:
    b = QPushButton(text, parent)
    if tone:
        b.setProperty("tone", tone)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click is not None:
        b.clicked.connect(lambda _=False: on_click())
    return b


__all__ = ["LAMP_COLOURS", "TONES", "Card", "Lamp", "NavRail", "Pill", "SectionHeader", "Toast", "ToastHost", "button", "label", "repolish"]

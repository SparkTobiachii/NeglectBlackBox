"""vrcn_host.ui.widgets - the widget kit of the host (Discord-like): ThemeAware, Card, Pill, Badge, Lamp / StatusDot, Avatar, AccountChip, IconButton,
SectionHeader, NavRail (+ NavItem), Toast / ToastHost, `label()` / `button()`.

Styled by theme/base.qss through objectName + dynamic properties (`role`, `tone`, `level`); `repolish()` after a property change makes Qt re-read the
stylesheet. NO literal colours in here (tests/vrcn/test_no_hardcoded_colours.py): anything painted reads `Theme.current()` (or the theme it was given)
AT PAINT TIME, and widgets with icons or painted colours implement `ThemeAware.on_theme` so a theme change re-tints them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen, QPixmap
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

from vrcn_host.theme import Theme

TONES = ("plain", "ok", "warn", "danger", "info", "gold", "accent")
LAMP_STATES = ("ok", "warn", "danger", "info", "off")
# lamp / dot state -> the token that colours it
LAMP_TOKENS = {"ok": "ok", "warn": "warn", "danger": "danger", "info": "info", "off": "text3"}
# presence words (VRChat / Discord) -> dot state
PRESENCE = {"online": "ok", "active": "ok", "join me": "info", "ask me": "warn", "busy": "danger", "offline": "off", "": "off"}


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def label(text: str = "", role: str = "", parent: QWidget | None = None) -> QLabel:
    """A QLabel with a text role base.qss styles: h1 / h2 / section / muted / small / mono / danger / ok / warn / info / link / accent."""
    w = QLabel(text, parent)
    if role:
        w.setProperty("role", role)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def button(text: str, tone: str = "", on_click: Callable[[], None] | None = None, parent: QWidget | None = None, icon: str = "") -> QPushButton:
    """tone: primary / secondary / danger / danger-soft / ok / ghost / link (base.qss)."""
    b = QPushButton(text, parent)
    if tone:
        b.setProperty("tone", tone)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        b.setIcon(Theme.current().qicon(icon, "accent_text" if tone in ("primary", "danger", "ok") else "text2"))
    if on_click is not None:
        b.clicked.connect(lambda _=False: on_click())
    return b


class ThemeAware:
    """Mixin for widgets that paint colours or hold tinted icons: `bind_theme(ctx)` (or a Bus / a Theme-less object with `.bus`) connects
    `Bus.theme_changed` to `on_theme(tokens)` + `update()`. The theme itself is `self.theme` (given or `Theme.current()`)."""

    _theme: Theme | None = None

    @property
    def theme(self) -> Theme:
        return self._theme if self._theme is not None else Theme.current()

    @theme.setter
    def theme(self, value: Theme | None) -> None:
        self._theme = value

    def bind_theme(self, ctx_or_bus: Any) -> None:
        bus = getattr(ctx_or_bus, "bus", ctx_or_bus)
        theme = getattr(ctx_or_bus, "theme", None)
        if isinstance(theme, Theme):
            self._theme = theme
        sig = getattr(bus, "theme_changed", None)
        if sig is not None:
            sig.connect(self._theme_changed)

    def _theme_changed(self, tokens: dict) -> None:
        try:
            self.on_theme(tokens)
            update = getattr(self, "update", None)
            if callable(update):
                update()
        except RuntimeError:  # the C++ widget is gone
            pass

    def on_theme(self, tokens: dict) -> None:
        """Re-read colours / re-tint icons. Called with the resolved token dict."""


class Card(QFrame):
    """A rounded card (`QFrame#card`, bg3, no border). `tone`: "" / flat (outline only) / accent / danger (coloured bar on the left). `body` is the
    vertical layout to fill."""

    def __init__(self, title: str = "", parent: QWidget | None = None, tone: str = ""):
        super().__init__(parent)
        self.setObjectName("card")
        if tone:
            self.setProperty("tone", tone)
        pad = Theme.current().metric("pad", 14)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(pad + 2, pad, pad + 2, pad)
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
    """A small rounded tag (`QLabel#pill`) with a tone: plain / ok / warn / danger / info / gold (= accent tint) / accent (filled)."""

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


class Badge(QLabel):
    """The small counter chip of a nav item (`QLabel#badge`, accent). Hidden when the text is empty."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set(text)

    def set(self, text: str) -> None:
        self.setText(text)
        self.setVisible(bool(text))


class StatusDot(QWidget, ThemeAware):
    """A round presence / state dot: `state` ok / warn / danger / info / off, painted with the theme's colour at paint time."""

    def __init__(self, state: str = "off", parent: QWidget | None = None, size: int = 8, theme: Theme | None = None):
        super().__init__(parent)
        self._theme = theme
        self.state = state if state in LAMP_STATES else "off"
        self._size = size
        self.setFixedSize(size + 2, size + 2)

    def set_state(self, state: str) -> None:
        state = state if state in LAMP_STATES else "off"
        if state != self.state:
            self.state = state
            self.update()

    def set_presence(self, word: str) -> None:
        self.set_state(PRESENCE.get(str(word).lower(), "off"))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = self.theme.qcolor(LAMP_TOKENS[self.state], 0.55 if self.state == "off" else None)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QRectF(1, 1, self._size, self._size))
        p.end()


class Lamp(StatusDot):
    """A lit bead (the status bar): like StatusDot but 10 px with a soft halo of the same colour when lit."""

    def __init__(self, state: str = "off", parent: QWidget | None = None, size: int = 10, theme: Theme | None = None):
        super().__init__(state, parent, size, theme)
        self.setFixedSize(size + 6, size + 6)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = self.theme.qcolor(LAMP_TOKENS[self.state], 0.55 if self.state == "off" else None)
        r = self._size / 2
        cx = cy = self.width() / 2
        p.setPen(Qt.PenStyle.NoPen)
        if self.state != "off":
            p.setBrush(self.theme.qcolor(LAMP_TOKENS[self.state], 0.28))
            p.drawEllipse(QPoint(int(cx), int(cy)), int(r + 3), int(r + 3))
        p.setBrush(colour)
        p.drawEllipse(QPoint(int(cx), int(cy)), int(r), int(r))
        p.end()


class Avatar(QWidget, ThemeAware):
    """A round avatar: the first letter of `name` on bg4 (or a pixmap, clipped round) with a presence dot bottom right (ring in bg1).
    `set_name`, `set_pixmap`, `set_presence("online" | "offline" | ...)` / `set_state("ok" | ...)`; `size` in px."""

    def __init__(self, name: str = "", size: int = 32, parent: QWidget | None = None, theme: Theme | None = None, dot: bool = True):
        super().__init__(parent)
        self._theme = theme
        self.name = name
        self.size_px = size
        self.pixmap: QPixmap | None = None
        self.state = "off"
        self.dot = dot
        self.setFixedSize(size, size)

    def set_name(self, name: str) -> None:
        self.name = name or ""
        self.update()

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self.pixmap = pixmap if pixmap is not None and not pixmap.isNull() else None
        self.update()

    def set_state(self, state: str) -> None:
        self.state = state if state in LAMP_STATES else "off"
        self.update()

    def set_presence(self, word: str) -> None:
        self.set_state(PRESENCE.get(str(word).lower(), "off"))

    def initial(self) -> str:
        return (self.name.strip()[:1] or "?").upper()

    def paintEvent(self, event) -> None:
        t = self.theme
        s = self.size_px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        circle = QRectF(0, 0, s, s)
        path = QPainterPath()
        path.addEllipse(circle)
        if self.pixmap is not None:
            p.save()
            p.setClipPath(path)
            p.drawPixmap(QRect(0, 0, s, s), self.pixmap.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
            p.restore()
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.qcolor("bg4"))
            p.drawEllipse(circle)
            f = t.font("h2" if s >= 40 else "")
            f.setBold(True)
            f.setPixelSize(max(9, int(s * 0.42)))
            p.setFont(f)
            p.setPen(QPen(t.qcolor("text")))
            p.drawText(circle, Qt.AlignmentFlag.AlignCenter, self.initial())
        if self.dot and s >= 20:
            d = max(8, int(s * 0.3))
            dot = QRectF(s - d, s - d, d, d)
            p.setPen(QPen(t.qcolor("bg1"), 2))
            p.setBrush(t.qcolor(LAMP_TOKENS[self.state], 0.7 if self.state == "off" else None))
            p.drawEllipse(dot)
        p.end()


class IconButton(QPushButton, ThemeAware):
    """A flat 28 px button with a tinted theme icon (`QPushButton#iconbtn`); `set_icon(name, colour_token)`."""

    def __init__(self, icon: str, tooltip: str = "", parent: QWidget | None = None, theme: Theme | None = None, colour: str = "text2"):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("iconbtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.icon_name, self.colour = icon, colour
        if tooltip:
            self.setToolTip(tooltip)
        self.on_theme({})

    def set_icon(self, name: str, colour: str | None = None) -> None:
        self.icon_name = name
        if colour:
            self.colour = colour
        self.on_theme({})

    def on_theme(self, tokens: dict) -> None:
        self.setIcon(self.theme.qicon(self.icon_name, self.colour))


class AccountChip(QFrame, ThemeAware):
    """Discord's user panel: avatar + name + status line (`QFrame#accountchip`). `set_account(name, status, pixmap)`; `clicked` on a press."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("accountchip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(8)
        self.avatar = Avatar("", 32, self, theme)
        lay.addWidget(self.avatar)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.setContentsMargins(0, 0, 0, 0)
        self.name = QLabel("Not logged in", self)
        self.name.setObjectName("accountname")
        self.status = QLabel("VRChat account", self)
        self.status.setObjectName("accountstatus")
        col.addWidget(self.name)
        col.addWidget(self.status)
        lay.addLayout(col, 1)

    def set_account(self, name: str, status: str = "", pixmap: QPixmap | None = None) -> None:
        self.name.setText(name or "Not logged in")
        self.status.setText(status or ("" if name else "VRChat account"))
        self.avatar.set_name(name)
        self.avatar.set_pixmap(pixmap)
        self.avatar.set_presence(status.split(" - ")[0] if status else "")

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)


class SectionHeader(QLabel):
    """The small caps group title of the navigation, the right column and settings pages (`role="section"`)."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text.upper(), parent)
        self.setProperty("role", "section")


class NavItem(QPushButton, ThemeAware):
    """One sidebar entry: tinted icon + label + badge chip on the right (`QPushButton#navitem`, checkable)."""

    def __init__(self, key: str, text: str, icon: str = "", parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(text, parent)
        self._theme = theme
        self.key, self.icon_name = key, icon
        self.setObjectName("navitem")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.addStretch(1)
        self.badge = Badge("", self)
        lay.addWidget(self.badge)
        self.toggled.connect(lambda _c: self.on_theme({}))
        self.on_theme({})

    def set_badge(self, text: str) -> None:
        self.badge.set(text)

    def on_theme(self, tokens: dict) -> None:
        if self.icon_name:
            self.setIcon(self.theme.qicon(self.icon_name, "text" if self.isChecked() else "text2"))


class NavRail(QFrame, ThemeAware):
    """The Discord-like sidebar: brand header (logo + name), caps group labels, NavItems (icon + label + badge), a footer with the account chip and the
    settings gear. `set_entries([(group, key, label, badge[, icon]), ...])` rebuilds the groups, `selected(key)` fires on a click, `select(key)` checks
    an entry without firing, `add_fixed(key, text, top, icon)` adds a host entry above the groups (Status) or into the footer (Settings)."""

    selected = Signal(str)

    def __init__(self, parent: QWidget | None = None, groups: tuple[str, ...] = ("Personal", "Neglect", "Tools"), theme: Theme | None = None, brand: str = "VRCN", logo: str = ""):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("nav")
        self.groups = groups
        self.buttons: dict[str, NavItem] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # header
        self.header = QFrame(self)
        self.header.setObjectName("navheader")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(14, 10, 10, 10)
        hl.setSpacing(10)
        self.logo = QLabel(self.header)
        self.logo.setFixedSize(24, 24)
        self.logo.setScaledContents(True)
        if logo:
            pix = QPixmap(logo)
            if not pix.isNull():
                self.logo.setPixmap(pix)
        hl.addWidget(self.logo)
        self.brand = QLabel(brand, self.header)
        self.brand.setObjectName("navbrand")
        hl.addWidget(self.brand, 1)
        outer.addWidget(self.header)
        self.top = QVBoxLayout()
        self.top.setContentsMargins(0, 8, 0, 0)
        self.top.setSpacing(0)
        outer.addLayout(self.top)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 0, 8)
        self.list.setSpacing(0)
        self.list.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        # footer: account chip + gear
        self.footer = QFrame(self)
        self.footer.setObjectName("navfooter")
        fl = QHBoxLayout(self.footer)
        fl.setContentsMargins(8, 6, 8, 6)
        fl.setSpacing(4)
        self.account = AccountChip(self.footer, theme)
        fl.addWidget(self.account, 1)
        self.bottom = QHBoxLayout()
        self.bottom.setSpacing(2)
        fl.addLayout(self.bottom)
        outer.addWidget(self.footer)

    def add_fixed(self, key: str, text: str, top: bool = True, icon: str = "") -> QPushButton:
        """A host entry outside the groups: above them (`top`, e.g. Status) or as a gear in the footer (Settings)."""
        if top:
            btn = self._button(key, text, icon or "home")
            self.top.addWidget(btn)
            return btn
        gear = IconButton(icon or "settings", text, self.footer, self._theme)
        gear.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
        self.bottom.addWidget(gear)
        return gear

    def _button(self, key: str, text: str, icon: str = "") -> NavItem:
        btn = NavItem(key, text, icon, theme=self._theme)
        btn.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
        self._group.addButton(btn)
        self.buttons[key] = btn
        return btn

    def set_entries(self, entries: list[tuple]) -> None:
        """`entries` = (group, key, label, badge[, icon]) in display order; group headers appear only for groups that have entries."""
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
            head = QLabel(group.upper())
            head.setObjectName("navgroup")
            self.list.insertWidget(pos, head)
            pos += 1
            for row in rows:
                _, key, text, badge = row[:4]
                icon = row[4] if len(row) > 4 else ""
                btn = self._button(key, text, icon)
                btn.set_badge(badge)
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

    def set_account(self, name: str, status: str = "", pixmap: QPixmap | None = None) -> None:
        self.account.set_account(name, status, pixmap)

    def on_theme(self, tokens: dict) -> None:
        for b in self.buttons.values():
            b.on_theme(tokens)
        for i in range(self.bottom.count()):
            w = self.bottom.itemAt(i).widget()
            if isinstance(w, IconButton):
                w.on_theme(tokens)


class Toast(QFrame):
    """One notification card (`QFrame#toast`, bg3 with a coloured bar on the left by `level`); `ToastHost` stacks them bottom right."""

    def __init__(self, title: str, text: str, level: str = "info", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setProperty("level", level if level in ("info", "warn", "danger", "ok") else "info")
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


__all__ = [
    "LAMP_STATES", "LAMP_TOKENS", "PRESENCE", "TONES", "AccountChip", "Avatar", "Badge", "Card", "IconButton", "Lamp", "NavItem", "NavRail", "Pill",
    "SectionHeader", "StatusDot", "ThemeAware", "Toast", "ToastHost", "button", "label", "repolish",
]

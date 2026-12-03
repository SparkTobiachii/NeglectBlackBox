"""vrcn_host.ui.widgets - the widget kit of the host (Discord-like): ThemeAware, Card, Pill, Badge, Lamp / StatusDot, Avatar, AccountChip, IconButton,
SectionHeader, NavRail (+ NavItem), Toast / ToastHost, `label()` / `button()`.

Styled by theme/base.qss through objectName + dynamic properties (`role`, `tone`, `level`); `repolish()` after a property change makes Qt re-read the
stylesheet. NO literal colours in here (tests/vrcn/test_no_hardcoded_colours.py): anything painted reads `Theme.current()` (or the theme it was given)
AT PAINT TIME, and widgets with icons or painted colours implement `ThemeAware.on_theme` so a theme change re-tints them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QGradient, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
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
        tone = tone if tone in TONES else "plain"
        if self.property("tone") == tone:
            return  # host 1.3.1: a repolish against the whole stylesheet only when the tone really changes (status pills are set every 2 s)
        self.setProperty("tone", tone)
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


class PageHeader(QWidget):
    """The ONE page header of Nebula (host 1.3.0): title (role h1, `#pageTitle`), a muted subtitle (`#pageSubtitle`), page actions on the right
    (`actions`, a QHBoxLayout). Every page uses it - the package's base classes, the tools pages and `add_page_header` for the rest."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("pageheader")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)  # never takes the page's free height
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title, "h1", self)
        self.title.setObjectName("pageTitle")
        col.addWidget(self.title)
        self.subtitle = label(subtitle, "muted", self)
        self.subtitle.setObjectName("pageSubtitle")
        # one line, never forcing the page wider (a wrapped label asks for its height at a guessed width - the gap under the title)
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.subtitle.setVisible(bool(subtitle))
        col.addWidget(self.subtitle)
        lay.addLayout(col, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        lay.addLayout(self.actions)

    def set_subtitle(self, text: str) -> None:
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))


def add_page_header(page: QWidget, title: str, subtitle: str = "") -> PageHeader | None:
    """Put a PageHeader on top of `page` (its top-level box layout, index 0); None when the page has no box layout (nothing is changed)."""
    from PySide6.QtWidgets import QBoxLayout

    lay = page.layout()
    if not isinstance(lay, QBoxLayout):
        return None
    head = PageHeader(title, subtitle, page)
    lay.insertWidget(0, head)
    page.page_header = head  # type: ignore[attr-defined]
    return head


class SectionHeader(QLabel):
    """The small caps group title of the navigation, the right column and settings pages (`role="section"`)."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text.upper(), parent)
        self.setProperty("role", "section")


class RightSection(QWidget, ThemeAware):
    """A section of the right column (host 1.2.0): a caps header with an optional count ("ALERTS · 3") and a fold chevron, the panel below it.
    A click on the header folds / unfolds it (`toggled(key, folded)`); `headless` sections (the profile head) show only the panel."""

    toggled = Signal(str, bool)

    def __init__(self, key: str, title: str, body: QWidget, parent: QWidget | None = None, theme: Theme | None = None, headless: bool = False):
        super().__init__(parent)
        self._theme = theme
        self.key, self.title, self.body = key, title, body
        self.folded = False
        self.count: int | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(0)
        self.head = QPushButton("", self)
        self.head.setObjectName("rightsection")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.head.clicked.connect(lambda _=False: self.set_folded(not self.folded, emit=True))
        self.head.setVisible(not headless)
        lay.addWidget(self.head)
        lay.addWidget(body)
        self.set_count(None)
        self.on_theme({})

    def header_text(self) -> str:
        return self.title.upper() + (f"  ·  {self.count}" if self.count is not None else "")

    def set_count(self, n: int | None) -> None:
        self.count = n
        self.head.setText(self.header_text())

    def set_folded(self, folded: bool, emit: bool = False) -> None:
        self.folded = folded
        self.body.setVisible(not folded)
        self.on_theme({})
        if emit:
            self.toggled.emit(self.key, folded)

    def on_theme(self, tokens: dict) -> None:
        self.head.setIcon(self.theme.qicon("chevron-right" if self.folded else "chevron-down", "text3"))
        self.head.setIconSize(QSize(12, 12))


class NavItem(QPushButton, ThemeAware):
    """One sidebar entry, painted (host 1.2.0): an accent pill with a soft glow when active, a glass hover, the tinted icon at a FIXED x (it does not
    move when the rail expands), the label + badge fading in with the rail's `progress` (0 = collapsed icon rail, 1 = expanded). `text()` is the
    label, `badge` the counter chip (shown only in the expanded rail), `sub` an optional second line (the account entry)."""

    ICON = 18
    ICON_X = 23  # icon centre at 32 px = the middle of the 64 px collapsed rail
    TEXT_X = 54

    def __init__(self, key: str, text: str, icon: str = "", parent: QWidget | None = None, theme: Theme | None = None, sub: str = "",
                 checkable: bool = True):
        super().__init__(text, parent)
        self._theme = theme
        self.key, self.icon_name, self.sub = key, icon, sub
        self.progress = 1.0
        self.presence = ""  # "" = no dot; else a LAMP state (the account entry)
        self.setObjectName("navitem")
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.badge = Badge("", self)
        self.badge.hide()
        self._badge_text = ""
        self.on_theme({})

    def item_height(self) -> int:
        base = self.theme.metric("nav_item_height", 34) + 2
        return base + (12 if self.sub else 0)

    def sizeHint(self) -> QSize:
        return QSize(64, self.item_height())

    def minimumSizeHint(self) -> QSize:
        return QSize(48, self.item_height())

    def set_badge(self, text: str) -> None:
        self._badge_text = text or ""
        self.badge.set(self._badge_text)
        self._place_badge()

    def set_progress(self, progress: float) -> None:
        self.progress = max(0.0, min(1.0, progress))
        self._place_badge()
        self.update()

    def set_sub(self, sub: str) -> None:
        self.sub = sub
        self.setFixedHeight(self.item_height())
        self.update()

    def _place_badge(self) -> None:
        show = bool(self._badge_text) and self.progress >= 0.98
        self.badge.setVisible(show)
        if show:
            self.badge.adjustSize()
            self.badge.move(self.width() - 18 - self.badge.width(), (self.height() - self.badge.height()) // 2)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place_badge()

    def on_theme(self, tokens: dict) -> None:
        self.setFixedHeight(self.item_height())
        self.update()

    def paintEvent(self, event) -> None:
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(10, 2, max(44, w - 20), h - 4)
        radius = min(10.0, float(t.metric("radius_md", 8)))
        active = self.isChecked()
        hover = self.underMouse()
        if active:
            gs = float(t.semantic.get("glow_strength", "0.6") or 0) / 0.6
            for i, a in ((6, 0.05 * gs), (4, 0.08 * gs), (2, 0.12 * gs)):  # the soft glow around the pill (token glow_strength)
                glow = QPainterPath()
                glow.addRoundedRect(r.adjusted(-i, -i / 2, i, i / 2), radius + i, radius + i)
                p.fillPath(glow, t.qcolor("accent", a))
            pill = QPainterPath()
            pill.addRoundedRect(r, radius, radius)
            p.fillPath(pill, t.qcolor("accent_soft"))
            p.setPen(QPen(t.qcolor("accent", 0.55), 1))
            p.drawPath(pill)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.qcolor("accent"))
            p.drawRoundedRect(QRectF(r.left() + 1, r.top() + h * 0.28, 3, r.height() - h * 0.56), 1.5, 1.5)
        elif hover:
            pill = QPainterPath()
            pill.addRoundedRect(r, radius, radius)
            p.fillPath(pill, t.qcolor("glass_hover"))
        colour = "text" if active or hover else "text2"
        if self.icon_name:
            top = (h - self.ICON) // 2
            t.qicon(self.icon_name, colour).paint(p, QRect(self.ICON_X, top, self.ICON, self.ICON))
        if self.presence:
            d = 8
            p.setPen(QPen(t.qcolor("bg1"), 2))
            p.setBrush(t.qcolor(LAMP_TOKENS.get(self.presence, "text3")))
            p.drawEllipse(QRectF(self.ICON_X + self.ICON - d + 2, (h + self.ICON) / 2 - d + 2, d, d))
        if self.progress > 0.05:
            p.setOpacity(min(1.0, (self.progress - 0.05) / 0.6))
            f = QFont(self.font())
            f.setWeight(QFont.Weight.DemiBold if active else QFont.Weight.Medium)
            p.setFont(f)
            right = (self.badge.width() + 26) if self.badge.isVisible() else 18
            tw = max(0, w - self.TEXT_X - right)
            fm = p.fontMetrics()
            p.setPen(QPen(t.qcolor("text" if active or hover else "text2")))
            if self.sub:
                p.drawText(QRectF(self.TEXT_X, 0, tw, h / 2 + 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, tw))
                small = QFont(f)
                small.setWeight(QFont.Weight.Normal)
                small.setPointSize(max(7, f.pointSize() - 2))
                p.setFont(small)
                p.setPen(QPen(t.qcolor("text3")))
                p.drawText(QRectF(self.TEXT_X, h / 2 + 1, tw, h / 2 - 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                           p.fontMetrics().elidedText(self.sub, Qt.TextElideMode.ElideRight, tw))
            else:
                p.drawText(QRectF(self.TEXT_X, 0, tw, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, tw))
        p.end()


class NavGroupHeader(QWidget, ThemeAware):
    """A group of the rail: a thin separator line in the collapsed rail, the caps name + a fold chevron in the expanded one (same height in both,
    so nothing jumps when the rail opens). A click (expanded rail only) folds / unfolds the group: `toggled(name)`."""

    toggled = Signal(str)
    HEIGHT = 26

    def __init__(self, name: str, parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self._theme = theme
        self.name = name
        self.folded = False
        self.progress = 1.0
        self.setFixedHeight(self.HEIGHT)
        self.setObjectName("navgroup")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def text(self) -> str:
        return self.name.upper()

    def set_progress(self, progress: float) -> None:
        self.progress = progress
        self.update()

    def set_folded(self, folded: bool) -> None:
        self.folded = folded
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.progress >= 0.5:
            self.toggled.emit(self.name)
            return
        super().mousePressEvent(e)

    def paintEvent(self, event) -> None:
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        if self.progress < 0.5:
            p.setOpacity(1.0 - self.progress * 2)
            p.setPen(QPen(t.qcolor("glass_line"), 1))
            p.drawLine(QPointF(20, h / 2 + 0.5), QPointF(44, h / 2 + 0.5))
            if self.folded:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.qcolor("text3"))
                for x in (27, 32, 37):
                    p.drawEllipse(QPointF(x, h / 2 + 0.5), 1.4, 1.4)
        else:
            p.setOpacity(min(1.0, (self.progress - 0.5) * 2))
            f = t.font("section")
            f.setPointSize(max(7, f.pointSize() - 1))
            p.setFont(f)
            p.setPen(QPen(t.qcolor("text3")))
            p.drawText(QRectF(20, 0, self.width() - 56, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
            t.qicon("chevron-right" if self.folded else "chevron-down", "text3").paint(p, QRect(self.width() - 34, (h - 14) // 2, 14, 14))
        p.end()


class ProfileHead(QFrame, ThemeAware):
    """The top of the open sidebar (host 1.3.0, modes expanded / compact): avatar, display name, presence line, a chevron. A click = `clicked`
    (the shell opens Settings > Accounts)."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("profilehead")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(64)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 14, 6)
        lay.setSpacing(10)
        self.avatar = Avatar("", 38, self, theme)
        lay.addWidget(self.avatar)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.name = QLabel("Not logged in", self)
        self.name.setObjectName("profilename")
        self.status = QLabel("Click to log in", self)
        self.status.setObjectName("profilestatus")
        col.addStretch(1)
        col.addWidget(self.name)
        col.addWidget(self.status)
        col.addStretch(1)
        lay.addLayout(col, 1)
        self.chevron = QLabel(self)
        self.chevron.setFixedSize(14, 14)
        lay.addWidget(self.chevron)
        self.on_theme({})

    def set_account(self, name: str, status: str = "", pixmap: QPixmap | None = None) -> None:
        self.name.setText(name or "Not logged in")
        word = status.split(" - ")[0] if status else ""
        self.status.setText((word.capitalize() if word else "") or ("" if name else "Click to log in"))
        self.avatar.set_name(name)
        self.avatar.set_pixmap(pixmap)
        self.avatar.set_presence(word)
        self.status.setProperty("tone", self.avatar.state)
        repolish(self.status)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)

    def on_theme(self, tokens: dict) -> None:
        self.chevron.setPixmap(self.theme.qicon("chevron-down", "text3").pixmap(14, 14))
        self.avatar.update()


class NavRail(QFrame, ThemeAware):
    """The sidebar. Host 1.3.0 modes (`set_mode`, settings `nav.mode`): "expanded" (always open at `nav_width`, profile head on top),
    "compact" (always open, narrower: COMPACT px), "icon" (the host 1.2.0 rail below; the default again since host 2.0.2, `nav_layout.DEFAULT_MODE`). It is painted as a floating rounded glass panel (inset
    PANEL_INSET px, `glass_highlight` reflection on top).

    Icon mode (host 1.2.0): a ~64 px glass icon rail that expands on hover - after `nav.hover_delay` (fast ~120 ms / calm ~300 ms) - to the
    theme's `nav_width` (~220 px), FLOATING over the content (the shell positions it over a fixed 64 px spacer, so pages never reflow). Collapsed:
    icons only, thin separators between groups, no badges / tooltips / avatar. Expanded: labels, group headers (click = fold, remembered), badges.
    Status on top; the account entry and the settings gear at the bottom. Right click: "Edit sidebar…" (`edit_requested`) / "Reset sidebar"
    (`reset_requested`).

    `set_entries([(group, key, label, badge[, icon]), ...])` in display order (groups in order of first appearance, or only the `groups` given);
    `selected(key)` on a click; `select(key)` checks without firing; `add_fixed(key, text, top, icon)` = Status (top) / Settings (footer).

    Scroll edges (host 1.3.1, owner fix 3): the list no longer slides hard under "Status" / above the footer - while there is more above (below)
    the list fades out over FADE_PX at that edge (an opacity mask on the list, so the glass under it stays as it is) and a hairline in
    `glass_line` separates it from the fixed entries (`fade_state()` = (top, bottom) for the tests)."""

    selected = Signal(str)
    edit_requested = Signal()
    reset_requested = Signal()
    folded_changed = Signal(list)
    COLLAPSED = 64
    COMPACT = 172
    MODES = ("expanded", "compact", "icon")
    PANEL_INSET = 6
    FADE_PX = 28

    def __init__(self, parent: QWidget | None = None, groups: tuple[str, ...] | None = None, theme: Theme | None = None, brand: str = "Nebula", logo: str = ""):
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("nav")
        self.glass = True
        self.groups = groups
        self.buttons: dict[str, NavItem] = {}
        self.headers: dict[str, NavGroupHeader] = {}
        self.group_keys: dict[str, list[str]] = {}
        self.folded: set[str] = set()
        self.progress = 0.0
        self.mode = "icon"
        self.timing: Callable[[], str] = lambda: "fast"
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.setMouseTracking(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # header: the logo stays at the rail's centre, the brand fades in
        self.header = QFrame(self)
        self.header.setObjectName("navheader")
        self.header.setFixedHeight(56)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(20, 0, 10, 0)
        hl.setSpacing(12)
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
        self.profile = ProfileHead(self, theme)
        self.profile.hide()
        outer.addWidget(self.profile)
        self.top = QVBoxLayout()
        self.top.setContentsMargins(0, 6, 0, 6)
        self.top.setSpacing(2)
        outer.addLayout(self.top)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("navlist")
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(0, 0, 0, 8)
        self.list.setSpacing(2)
        self.list.addStretch(1)
        self.scroll.setWidget(inner)
        outer.addWidget(self.scroll, 1)
        self._fade = QGraphicsOpacityEffect(self.scroll.viewport())
        self._fade.setOpacity(1.0)  # the default is 0.7
        self._fade.setEnabled(False)
        self.scroll.viewport().setGraphicsEffect(self._fade)
        self._fade_edges = (False, False)
        bar = self.scroll.verticalScrollBar()
        bar.valueChanged.connect(lambda _=0: self._update_fade())
        bar.rangeChanged.connect(lambda _a=0, _b=0: self._update_fade())
        # footer: account entry + settings gear (both NavItems, no avatar in the collapsed rail)
        self.footer = QFrame(self)
        self.footer.setObjectName("navfooter")
        fl = QVBoxLayout(self.footer)
        fl.setContentsMargins(0, 6, 0, 8)
        fl.setSpacing(2)
        self.account = NavItem("account", "Not logged in", "user", self.footer, theme, sub="Click to log in", checkable=False)
        self.account.presence = "off"
        self.profile.clicked.connect(self.account.click)
        fl.addWidget(self.account)
        self.bottom = fl
        outer.addWidget(self.footer)
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(lambda v: self._apply_width(int(v)))
        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.timeout.connect(lambda: self.set_expanded(True))
        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.timeout.connect(lambda: self.set_expanded(False))
        self.resize(self.COLLAPSED, 600)
        self._apply_width(self.COLLAPSED)

    # -- geometry / hover
    def expanded_width(self) -> int:
        if self.mode == "compact":
            return self.COMPACT
        return max(160, self.theme.metric("nav_width", 220))

    def docked_width(self) -> int:
        """The width the page keeps free for the rail: the open width in expanded / compact, the icon rail otherwise."""
        return self.COLLAPSED if self.mode == "icon" else self.expanded_width()

    def set_mode(self, mode: str) -> None:
        self.mode = mode if mode in self.MODES else "icon"
        self._open_timer.stop()
        self._close_timer.stop()
        self._anim.stop()
        docked = self.mode != "icon"
        self.header.setVisible(not docked)
        self.profile.setVisible(docked)
        self.account.setVisible(not docked)
        self._apply_width(self.docked_width())

    def is_expanded(self) -> bool:
        return self.progress >= 0.999

    def _timing(self) -> tuple[int, int]:
        from vrcn_host.ui.nav_layout import HOVER_DELAYS

        try:
            key = str(self.timing() or "fast")
        except Exception:
            key = "fast"
        return HOVER_DELAYS.get(key, HOVER_DELAYS["fast"])

    def set_expanded(self, on: bool, animate: bool = True) -> None:
        if self.mode != "icon":
            return  # expanded / compact are always open
        target = self.expanded_width() if on else self.COLLAPSED
        self._anim.stop()
        duration = self.theme.anim_ms(self._timing()[1])
        if not animate or self.width() == target or duration <= 0:
            self._apply_width(target)
            return
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(self.width())
        self._anim.setEndValue(target)
        self._anim.start()

    def _apply_width(self, w: int) -> None:
        span = max(1, self.expanded_width() - self.COLLAPSED)
        self.progress = 1.0 if self.mode != "icon" else max(0.0, min(1.0, (w - self.COLLAPSED) / span))
        if self.width() != w:
            self.resize(w, self.height())
        self.brand.setVisible(self.progress > 0.4)
        for b in [*self.buttons.values(), self.account, *self._footer_items()]:
            b.set_progress(self.progress)
        for hdr in self.headers.values():
            hdr.set_progress(self.progress)
        self.update()

    def _footer_items(self) -> list[NavItem]:
        out = []
        for i in range(self.bottom.count()):
            w = self.bottom.itemAt(i).widget()
            if isinstance(w, NavItem) and w is not self.account:
                out.append(w)
        return out

    def enterEvent(self, e) -> None:
        self._close_timer.stop()
        if self.mode == "icon" and not self.is_expanded():
            self._open_timer.start(self._timing()[0])
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._open_timer.stop()
        if self.mode == "icon" and self.progress > 0:
            self._close_timer.start(120)
        super().leaveEvent(e)

    def contextMenuEvent(self, e) -> None:
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction("Edit sidebar…", self.edit_requested.emit)
        menu.addAction("Unfold all groups", self.unfold_all)
        menu.addSeparator()
        menu.addAction("Reset sidebar", self.reset_requested.emit)
        menu.exec(e.globalPos())

    def fade_state(self) -> tuple[bool, bool]:
        """(more above, more below) of the scrolling list - the edges that fade."""
        return self._fade_edges

    def _update_fade(self) -> None:
        bar = self.scroll.verticalScrollBar()
        top, bottom = bar.value() > bar.minimum(), bar.value() < bar.maximum()
        h = max(1, self.scroll.viewport().height())
        if (top, bottom) != self._fade_edges or top or bottom:
            f = min(0.45, self.FADE_PX / h)
            grad = QLinearGradient(0, 0, 0, 1)
            grad.setCoordinateMode(QGradient.CoordinateMode.ObjectBoundingMode)
            grad.setColorAt(0.0, Qt.GlobalColor.transparent if top else Qt.GlobalColor.black)
            grad.setColorAt(f, Qt.GlobalColor.black)
            grad.setColorAt(1.0 - f, Qt.GlobalColor.black)
            grad.setColorAt(1.0, Qt.GlobalColor.transparent if bottom else Qt.GlobalColor.black)
            self._fade.setOpacityMask(grad)
        self._fade.setEnabled(top or bottom)
        if (top, bottom) != self._fade_edges:
            self._fade_edges = (top, bottom)
            self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._update_fade()

    def paintEvent(self, e) -> None:
        from vrcn_host.ui.frame import paint_glass

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        i = self.PANEL_INSET
        panel = QRectF(self.rect()).adjusted(i, i, -2, -i)
        radius = float(self.theme.metric("radius_lg", 14))
        paint_glass(self, p, panel, radius, "glass_bg", "all", self._theme)
        if self.mode == "icon" and self.progress > 0.02:  # the floating open rail gets a stronger tint so the page under it never shows through
            path = QPainterPath()
            path.addRoundedRect(panel, radius, radius)
            p.setOpacity(self.progress * 0.55)
            p.fillPath(path, self.theme.qcolor("bg1"))
            p.setOpacity(1.0)
        top, bottom = self._fade_edges
        if top or bottom:  # hairlines between the scrolling list and the fixed entries (only while something is hidden on that side)
            g = self.scroll.geometry()
            p.setPen(QPen(self.theme.qcolor("glass_line"), 1))
            x1, x2 = panel.left() + 14, panel.right() - 14
            if top:
                p.drawLine(QPointF(x1, g.top() + 0.5), QPointF(x2, g.top() + 0.5))
            if bottom:
                p.drawLine(QPointF(x1, g.bottom() + 0.5), QPointF(x2, g.bottom() + 0.5))
        p.end()

    # -- entries
    def add_fixed(self, key: str, text: str, top: bool = True, icon: str = "") -> QPushButton:
        """A host entry outside the groups: above them (`top`, e.g. Status) or at the bottom (Settings, not checkable)."""
        if top:
            btn = self._button(key, text, icon or "home")
            self.top.addWidget(btn)
            return btn
        item = NavItem(key, text, icon or "settings", self.footer, self._theme, checkable=False)
        item.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
        item.set_progress(self.progress)
        self.bottom.addWidget(item)
        return item

    def _button(self, key: str, text: str, icon: str = "") -> NavItem:
        btn = NavItem(key, text, icon, theme=self._theme)
        btn.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
        btn.set_progress(self.progress)
        self._group.addButton(btn)
        self.buttons[key] = btn
        return btn

    def set_entries(self, entries: list[tuple]) -> None:
        """`entries` = (group, key, label, badge[, icon]) in display order; a group header appears only for a group that has entries."""
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                if isinstance(w, QPushButton):
                    self._group.removeButton(w)
                w.hide()
                w.deleteLater()
        top_keys = {k for k, b in self.buttons.items() if b.parentWidget() is not None and self.top.indexOf(b) >= 0}
        self.buttons = {k: b for k, b in self.buttons.items() if k in top_keys}
        self.headers, self.group_keys = {}, {}
        order: list[str] = []
        for e in entries:
            if e[0] not in order and (self.groups is None or e[0] in self.groups):
                order.append(e[0])
        if self.groups is not None:
            order = [g for g in self.groups if g in order]
        pos = 0
        for group in order:
            rows = [e for e in entries if e[0] == group]
            hdr = NavGroupHeader(group, theme=self._theme)
            hdr.set_folded(group in self.folded)
            hdr.set_progress(self.progress)
            hdr.toggled.connect(self.toggle_group)
            self.headers[group] = hdr
            self.list.insertWidget(pos, hdr)
            pos += 1
            self.group_keys[group] = []
            for row in rows:
                _, key, text, badge = row[:4]
                icon = row[4] if len(row) > 4 else ""
                btn = self._button(key, text, icon)
                btn.set_badge(badge)
                btn.setVisible(group not in self.folded)
                self.list.insertWidget(pos, btn)
                self.group_keys[group].append(key)
                pos += 1

    def toggle_group(self, name: str) -> None:
        self.set_folded(name, name not in self.folded)

    def set_folded(self, name: str, folded: bool) -> None:
        if folded:
            self.folded.add(name)
        else:
            self.folded.discard(name)
        hdr = self.headers.get(name)
        if hdr is not None:
            hdr.set_folded(folded)
        for key in self.group_keys.get(name, []):
            btn = self.buttons.get(key)
            if btn is not None:
                btn.setVisible(not folded)
        self.folded_changed.emit(sorted(self.folded))

    def unfold_all(self) -> None:
        for name in list(self.folded):
            self.set_folded(name, False)

    def select(self, key: str) -> bool:
        btn = self.buttons.get(key)
        if btn is None:
            return False
        btn.setChecked(True)
        return True

    def keys(self) -> list[str]:
        return [k for k, b in self.buttons.items() if b.parent() is not None]

    def set_account(self, name: str, status: str = "", pixmap: QPixmap | None = None) -> None:
        self.profile.set_account(name, status, pixmap)
        self.account.setText(name or "Not logged in")
        self.account.set_sub(status or ("" if name else "Click to log in") or " ")
        self.account.presence = PRESENCE.get(str(status.split(" - ")[0] if status else "").lower(), "off")
        self.account.update()

    def on_theme(self, tokens: dict) -> None:
        for b in [*self.buttons.values(), self.account, *self._footer_items()]:
            b.on_theme(tokens)
        self.profile.on_theme(tokens)
        if self.mode != "icon":
            self._apply_width(self.docked_width())
        else:
            self._apply_width(self.expanded_width() if self.progress >= 0.999 else self.COLLAPSED if self.progress <= 0 else self.width())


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
        """`Bus.alert` payload: {"kind", "level", "title", "text", "toast", ...}; `toast` False = no pop-up (host 1.2.0 honours it)."""
        if not isinstance(payload, dict):
            return
        if payload.get("toast", True) is False:  # package 1.1.1+: alerts.toast_level decided "no pop-up" (a missing field = toast, old packages)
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
    "LAMP_STATES", "LAMP_TOKENS", "PRESENCE", "TONES", "AccountChip", "Avatar", "Badge", "Card", "IconButton", "Lamp", "NavGroupHeader", "NavItem", "NavRail", "PageHeader", "Pill", "ProfileHead",
    "RightSection", "SectionHeader", "StatusDot", "ThemeAware", "Toast", "ToastHost", "add_page_header", "button", "label", "repolish",
]

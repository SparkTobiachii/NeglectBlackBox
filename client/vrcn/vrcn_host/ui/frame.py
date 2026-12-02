"""vrcn_host.ui.frame - the frameless window chrome: own title bar (logo, title, minimise / maximise / close as flat tinted icons, close hover in
`danger`), dragging by the title bar, resizing by the edges (8 px margin) through the window system (`QWindow.startSystemMove / startSystemResize`,
Qt 6), a fallback that moves the window by hand.

`FramelessWindow.content` is the widget below the title bar; subclasses put their layout there. `FramelessWindow.root` (`QWidget#root`) paints the
theme's wallpaper (`bg_image` + `bg_image_opacity` / `bg_image_blur` / `bg_image_fit` fill | fit | tile) under everything: `set_wallpaper(tokens)`.
The blur is a one-off QGraphicsBlurEffect render of the source image (cached per path + radius, source scaled to <= 1600 px first), so a blurred
wallpaper costs one render at load, not one per paint. On Windows the native frame is gone (Qt.FramelessWindowHint); the taskbar button and Alt+Tab
stay. The real look (DPI, snapping) can only be judged on Windows - offscreen tests only build and show it.

Host 1.2.0: under the wallpaper `RootWidget` paints the theme's gradient (`bg_gradient` on: a soft accent glow top left + a fainter one bottom right
over bg2, `bg_gradient_strength`), composed ONCE per resize / theme change into a cached pixmap. Qt has no live backdrop blur, so `backdrop()` is a
blurred copy of that composition (downscaled, QGraphicsBlurEffect, cached); `paint_glass(widget, painter, ...)` lets a glass surface (sidebar, right
column, title / status bar, glass cards) draw its crop of it, then a tint (`glass_bg` / `glass_card`) and a soft 1 px edge (`glass_line`)."""

from __future__ import annotations

import logging
import platform
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from vrcn_host.theme import Theme

log = logging.getLogger("vrcn.frame")
EDGE = 8
WALLPAPER_MAX = 1600
SHADOW = 12  # px of soft shadow around the rounded window (Windows 10 / Linux; 0 while maximised)
BACKDROP_SCALE = 6  # the glass backdrop is blurred at 1/6 size (cheap, and the blur hides the scaling)
BACKDROP_BLUR = 10
_BLUR_CACHE: dict[tuple[str, int], QPixmap] = {}


def blurred_pixmap(path: str, radius: int) -> QPixmap:
    """The image at `path`, scaled to at most WALLPAPER_MAX px and blurred by `radius` px (0 = sharp); a null pixmap when it cannot be read. Cached."""
    key = (str(path), int(radius))
    hit = _BLUR_CACHE.get(key)
    if hit is not None:
        return hit
    pix = QPixmap(str(path))
    if pix.isNull():
        return pix
    if max(pix.width(), pix.height()) > WALLPAPER_MAX:
        pix = pix.scaled(WALLPAPER_MAX, WALLPAPER_MAX, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if radius > 0:
        try:
            from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

            scene = QGraphicsScene()
            item = QGraphicsPixmapItem(pix)
            effect = QGraphicsBlurEffect()
            effect.setBlurRadius(radius)
            item.setGraphicsEffect(effect)
            scene.addItem(item)
            out = QPixmap(pix.size())
            out.fill(Qt.GlobalColor.transparent)
            p = QPainter(out)
            scene.render(p, QRectF(out.rect()), QRectF(pix.rect()))
            p.end()
            pix = out
        except Exception:
            log.debug("blur failed, using the sharp image", exc_info=True)
    if len(_BLUR_CACHE) > 6:
        _BLUR_CACHE.clear()
    _BLUR_CACHE[key] = pix
    return pix


class RootWidget(QWidget):
    """`QWidget#root`: bg2, the theme gradient, the wallpaper (if any) with opacity - composed once into `_bg` (per size + theme), then the rest of
    the UI above it. `backdrop()` is the blurred copy glass surfaces paint (see `paint_glass`)."""

    def __init__(self, parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self.setObjectName("root")
        self.setMouseTracking(True)
        self._theme = theme
        self.wallpaper: QPixmap | None = None
        self.opacity = 1.0
        self.fit = "fill"
        self.gradient = False
        self.strength = 0.5
        self._bg: QPixmap | None = None
        self._backdrop: QPixmap | None = None

    @property
    def theme(self) -> Theme:
        return self._theme if self._theme is not None else Theme.current()

    def set_wallpaper(self, tokens: dict) -> None:
        """From the resolved theme tokens: bg_image (path), bg_image_opacity (0..1), bg_image_blur (px), bg_image_fit, bg_gradient, bg_gradient_strength."""
        path = str(tokens.get("bg_image") or "")
        try:
            self.opacity = max(0.0, min(1.0, float(tokens.get("bg_image_opacity", 1) or 1)))
        except (TypeError, ValueError):
            self.opacity = 1.0
        try:
            blur = int(float(str(tokens.get("bg_image_blur", "0")).rstrip("px") or 0))
        except ValueError:
            blur = 0
        self.fit = str(tokens.get("bg_image_fit") or "fill")
        self.gradient = str(tokens.get("bg_gradient") or "off") == "on"
        try:
            self.strength = max(0.0, min(1.0, float(tokens.get("bg_gradient_strength", 0.5) or 0)))
        except (TypeError, ValueError):
            self.strength = 0.5
        self.wallpaper = blurred_pixmap(path, blur) if path and Path(path).is_file() else None
        if self.wallpaper is not None and self.wallpaper.isNull():
            self.wallpaper = None
        self.invalidate()

    def invalidate(self) -> None:
        self._bg = None
        self._backdrop = None
        self.update()
        for w in self.findChildren(QWidget):
            if getattr(w, "glass", False):
                w.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._bg = None
        self._backdrop = None

    def compose(self) -> QPixmap:
        """bg2 + gradient + wallpaper at the widget's size (device pixels), cached until the next resize / theme change."""
        dpr = self.devicePixelRatioF()
        w, h = max(1, self.width()), max(1, self.height())
        key = (w, h, dpr)
        if self._bg is not None and getattr(self, "_bg_key", None) == key:
            # host 1.3.1: keyed by (size, ratio). Before, QSize * 1.25 (rounded) was compared with int(w * 1.25) (truncated): at 125 / 150 %
            # about every second window size never matched and the whole background was rebuilt on EVERY repaint (lag at scaled screens)
            return self._bg
        self._bg_key = key
        pix = QPixmap(int(w * dpr), int(h * dpr))
        pix.setDevicePixelRatio(dpr)
        t = self.theme
        pix.fill(t.qcolor("bg2"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.gradient and self.strength > 0:
            self._paint_gradient(p, w, h)
        if self.wallpaper is not None:
            self._paint_wallpaper(p, QRect(0, 0, w, h))
        p.end()
        self._bg = pix
        return pix

    def _paint_gradient(self, p: QPainter, w: int, h: int) -> None:
        t, s = self.theme, self.strength
        big = max(w, h)
        for cx, cy, radius, alpha in ((w * 0.16, -h * 0.12, big * 0.85, 0.42 * s), (w * 1.02, h * 1.08, big * 0.7, 0.22 * s), (w * 0.55, h * 0.45, big * 0.6, 0.06 * s)):
            g = QRadialGradient(QPointF(cx, cy), radius)
            g.setColorAt(0.0, t.qcolor("bg_gradient_color", alpha))
            g.setColorAt(0.55, t.qcolor("bg_gradient_color", alpha * 0.35))
            g.setColorAt(1.0, t.qcolor("bg_gradient_color", 0.0))
            p.fillRect(QRectF(0, 0, w, h), g)

    def _paint_wallpaper(self, p: QPainter, r: QRect) -> None:
        pix = self.wallpaper
        if pix is None:
            return
        p.save()
        p.setOpacity(self.opacity)
        if self.fit == "tile":
            p.drawTiledPixmap(r, pix)
        elif self.fit == "fit":
            scaled = pix.scaled(r.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((r.width() - scaled.width()) // 2, (r.height() - scaled.height()) // 2, scaled)
        else:  # fill: cover, centred crop
            scaled = pix.scaled(r.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((r.width() - scaled.width()) // 2, (r.height() - scaled.height()) // 2, scaled)
        p.restore()

    def backdrop(self) -> QPixmap:
        """The composition blurred (for glass surfaces), in LOGICAL pixels of this widget's size; cached."""
        if self._backdrop is not None and self._backdrop.size() == self.size():
            return self._backdrop
        bg = self.compose()
        small = bg.scaled(max(1, self.width() // BACKDROP_SCALE), max(1, self.height() // BACKDROP_SCALE), Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
        small.setDevicePixelRatio(1.0)
        blurred = _blur(small, self.theme.metric("glass_blur", BACKDROP_BLUR) / BACKDROP_SCALE * 2)
        self._backdrop = blurred.scaled(self.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return self._backdrop

    def window_radius(self) -> float:
        """The outer corner radius this root paints: the theme's `window_radius` while the window draws its own rounding (translucent, not
        maximised), else 0."""
        win = self.window()
        if not getattr(win, "rounded", False) or win.isMaximized() or win.isFullScreen():
            return 0.0
        return float(self.theme.metric("window_radius", 10))

    def outline(self) -> QPainterPath:
        path = QPainterPath()
        radius = self.window_radius()
        if radius > 0:
            path.addRoundedRect(QRectF(self.rect()), radius, radius)
        else:
            path.addRect(QRectF(self.rect()))
        return path

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = self.window_radius()
        dirty = e.rect() & self.rect()
        inner = self.rect().adjusted(int(radius) + 1, int(radius) + 1, -int(radius) - 1, -int(radius) - 1)
        corners = radius > 0 and not (dirty.left() >= inner.left() and dirty.right() <= inner.right()) \
            and not (dirty.top() >= inner.top() and dirty.bottom() <= inner.bottom())
        path = self.outline()
        if corners:  # host 1.3.1: the rounded clip only when the dirty area reaches a corner (a hover repaint never does)
            p.setClipPath(path)
        comp = self.compose()
        ratio = comp.devicePixelRatio() or 1.0
        src = QRectF(dirty.x() * ratio, dirty.y() * ratio, dirty.width() * ratio, dirty.height() * ratio)
        p.drawPixmap(QRectF(dirty), comp, src)  # only the dirty part (was: the whole window on every repaint)
        p.setClipping(False)
        if radius > 0 and not inner.contains(dirty):  # the window's own 1 px edge (Windows 10 / Linux), only where the dirty area reaches it
            p.setPen(QPen(self.theme.qcolor("glass_line" if self.theme.is_dark else "line"), 1))
            p.drawPath(path.translated(0.5, 0.5))
        p.end()


class ShadowFrame(QWidget):
    """The transparent margin around the rounded window (Windows 10 / Linux): a soft shadow, so the window floats. A barely visible base keeps the
    margin clickable on Windows (fully transparent pixels of a layered window let clicks through), which is where the edges resize the window."""

    def __init__(self, parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self._theme = theme
        self.setMouseTracking(True)

    def paintEvent(self, e) -> None:
        win = self.window()
        m = SHADOW if getattr(win, "rounded", False) and not (win.isMaximized() or win.isFullScreen()) else 0
        if m <= 0:
            return
        t = self._theme if self._theme is not None else Theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), t.qcolor("shadow", 1 / 255))
        radius = t.metric("window_radius", 10)
        for i in range(m):  # outer rings faint, inner rings darker
            a = 0.22 * ((i + 1) / m) ** 2
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()).adjusted(i, i + 2, -i, -i + 2), radius + m - i, radius + m - i)
            p.fillPath(path, t.qcolor("shadow", a / m * 3))
        p.end()


def windows_build() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(platform.version().split(".")[-1])
    except (ValueError, IndexError):
        return 0


DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_BORDER_COLOR = 33, 34
DWMWCP_DONOTROUND, DWMWCP_ROUND = 1, 2
DWMWA_COLOR_NONE, DWMWA_COLOR_DEFAULT = 0xFFFFFFFE, 0xFFFFFFFF


def dwm_round_corners(widget: QWidget, rounded: bool = True) -> bool:
    """Windows 11 (build >= 22000): ask the DWM to round the window corners (DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND); the system keeps its
    shadow, snapping and the 1 px border. False elsewhere / when the call fails.
    Host 1.3.4: `rounded=False` while maximised. Qt maximises a frameless window by moving it onto the work area (no WS_MAXIMIZE), so the DWM still
    rounds its corners and draws its half-transparent 1 px border on it - the window behind showed through that border at every screen edge.
    Maximised = no rounding and no border colour (DWMWA_COLOR_NONE); back to normal = rounding + the system's border (DWMWA_COLOR_DEFAULT)."""
    if windows_build() < 22000:
        return False
    try:
        import ctypes

        hwnd = int(widget.winId())
        pref = ctypes.c_int(DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND)
        hr = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))  # type: ignore[attr-defined]
        colour = ctypes.c_uint(DWMWA_COLOR_DEFAULT if rounded else DWMWA_COLOR_NONE)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(colour), ctypes.sizeof(colour))  # type: ignore[attr-defined]
        return hr == 0
    except (OSError, AttributeError, ValueError):
        log.debug("DWM corner preference failed", exc_info=True)
        return False


def _blur(pix: QPixmap, radius: float) -> QPixmap:
    if radius <= 0:
        return pix
    try:
        from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

        scene = QGraphicsScene()
        item = QGraphicsPixmapItem(pix)
        effect = QGraphicsBlurEffect()
        effect.setBlurRadius(radius)
        effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
        item.setGraphicsEffect(effect)
        scene.addItem(item)
        out = QPixmap(pix.size())
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        scene.render(p, QRectF(out.rect()), QRectF(pix.rect()))
        p.end()
        return out
    except Exception:
        log.debug("backdrop blur failed", exc_info=True)
        return pix


def root_of(widget: QWidget) -> RootWidget | None:
    w = widget.parentWidget()
    while w is not None:
        if isinstance(w, RootWidget):
            return w
        w = w.parentWidget()
    return None


def rounded_path(r: QRectF, radius: float, corners: str = "all") -> QPainterPath:
    """A rect with rounded `corners`: "all", "top", "bottom", "left", "right" or "" (square)."""
    path = QPainterPath()
    if radius <= 0 or not corners:
        path.addRect(r)
        return path
    if corners == "all":
        path.addRoundedRect(r, radius, radius)
        return path
    tl = radius if corners in ("top", "left") else 0
    tr = radius if corners in ("top", "right") else 0
    br = radius if corners in ("bottom", "right") else 0
    bl = radius if corners in ("bottom", "left") else 0
    x1, y1, x2, y2 = r.left(), r.top(), r.right(), r.bottom()
    path.moveTo(x1 + tl, y1)
    path.lineTo(x2 - tr, y1)
    path.quadTo(x2, y1, x2, y1 + tr)
    path.lineTo(x2, y2 - br)
    path.quadTo(x2, y2, x2 - br, y2)
    path.lineTo(x1 + bl, y2)
    path.quadTo(x1, y2, x1, y2 - bl)
    path.lineTo(x1, y1 + tl)
    path.quadTo(x1, y1, x1 + tl, y1)
    path.closeSubpath()
    return path


def paint_glass(widget: QWidget, p: QPainter, rect: QRectF | None = None, radius: float = 0.0, tint: str = "glass_bg", edges: str = "",
                theme: Theme | None = None, corners: str = "all") -> None:
    """Paint a glass surface into `rect` of `widget` (default: the whole widget): the crop of the window's blurred backdrop, the `tint` token over it,
    and a 1 px `glass_line` edge - all edges ("all", with `radius`) or only some ("l", "r", "t", "b" combined, e.g. "rb"). Outside a Nebula window (no
    RootWidget) or with `glass_opacity` 1 the tint alone is painted (it is then opaque)."""
    t = theme if theme is not None else Theme.current()
    r = QRectF(widget.rect()) if rect is None else QRectF(rect)
    path = rounded_path(r, radius, corners)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipPath(path)
    root = root_of(widget)
    try:
        glass = float(t.semantic.get("glass_opacity", "1"))
    except (TypeError, ValueError):
        glass = 1.0
    if root is not None and glass < 1:
        off = widget.mapTo(root, QPoint(0, 0))
        p.drawPixmap(r.toRect(), root.backdrop(), r.translated(off.x(), off.y()).toRect())
    p.fillPath(path, t.qcolor(tint))
    p.restore()
    if edges:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, edges == "all")
        p.setPen(QPen(t.qcolor("glass_line"), 1))
        if edges == "all":
            p.drawPath(path.translated(0.5, 0.5) if radius <= 0 else path)
            shine = t.qcolor("glass_shine")
            if shine.alpha() > 0:  # the liquid reflection: a light line along the top edge, fading out to both sides
                from PySide6.QtGui import QLinearGradient

                g = QLinearGradient(r.left(), 0, r.right(), 0)
                clear = t.qcolor("glass_shine", 0)
                g.setColorAt(0.0, clear)
                g.setColorAt(0.3, shine)
                g.setColorAt(0.7, shine)
                g.setColorAt(1.0, clear)
                p.setPen(QPen(g, 1))
                p.drawLine(QPointF(r.left() + radius, r.top() + 1.0), QPointF(r.right() - radius, r.top() + 1.0))
        else:
            x1, y1, x2, y2 = r.left(), r.top(), r.right(), r.bottom()
            if "l" in edges:
                p.drawLine(QPointF(x1 + 0.5, y1), QPointF(x1 + 0.5, y2))
            if "r" in edges:
                p.drawLine(QPointF(x2 - 0.5, y1), QPointF(x2 - 0.5, y2))
            if "t" in edges:
                p.drawLine(QPointF(x1, y1 + 0.5), QPointF(x2, y1 + 0.5))
            if "b" in edges:
                p.drawLine(QPointF(x1, y2 - 0.5), QPointF(x2, y2 - 0.5))
        p.restore()


class GlassFrame(QFrame):
    """A QFrame that paints itself as glass (`paint_glass`); `edges` / `radius` / `tint` pick the look. The stylesheet must leave its background
    transparent (base.qss does for #nav, #right, #titlebar, #statusbar, #glass)."""

    glass = True

    def __init__(self, parent: QWidget | None = None, edges: str = "", radius: float = 0.0, tint: str = "glass_bg", theme: Theme | None = None,
                 window_corners: str = ""):
        super().__init__(parent)
        self.edges, self.radius, self.tint, self._theme = edges, radius, tint, theme
        self.window_corners = window_corners  # "top" (title bar) / "bottom" (status bar): follow the window's own rounding

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        if self.window_corners:
            root = root_of(self)
            radius = root.window_radius() if root is not None else 0.0
            paint_glass(self, p, None, radius, self.tint, self.edges, self._theme, self.window_corners if radius > 0 else "")
        else:
            paint_glass(self, p, None, self.radius, self.tint, self.edges, self._theme)
        p.end()


class TitleBar(GlassFrame):
    """Logo + title on the left, `extra` (e.g. the right-column toggle), three flat window buttons on the right. A double click toggles maximise; a
    press starts a system move."""

    def __init__(self, window: FramelessWindow, title: str, logo: str = "", theme: Theme | None = None):
        super().__init__(window, edges="b", theme=theme, window_corners="top")
        self.window_ = window
        self.theme = theme
        self.setObjectName("titlebar")
        self.setFixedHeight(38)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 0, 0)
        lay.setSpacing(8)
        self.logo = QLabel(self)
        if logo:
            pix = QPixmap(logo)
            if not pix.isNull():
                self.logo.setPixmap(pix.scaledToHeight(18, Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(self.logo)
        self.title = QLabel(title, self)
        self.title.setObjectName("title")
        lay.addWidget(self.title)
        lay.addStretch(1)
        self.extra = QHBoxLayout()
        self.extra.setSpacing(6)
        lay.addLayout(self.extra)
        self.btn_min = self._button("minimize", "min", window.showMinimized)
        self.btn_max = self._button("maximize", "max", window.toggle_maximized)
        self.btn_close = self._button("close", "close", window.close_requested)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(b)
        self._press: QPoint | None = None
        self.retint()

    def _button(self, icon: str, tone: str, slot) -> QPushButton:
        b = QPushButton("", self)
        b.setObjectName("winbtn")
        b.setProperty("tone", tone)
        b.setProperty("icon_name", icon)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _=False: slot())
        return b

    def retint(self) -> None:
        """Tint the window button icons with the current theme (called after every theme change)."""
        theme = self.theme if self.theme is not None else Theme.current()
        for b in (self.btn_min, self.btn_max, self.btn_close):
            b.setIcon(theme.qicon(str(b.property("icon_name")), "text2"))

    def set_maximized(self, maximized: bool) -> None:
        self.btn_max.setProperty("icon_name", "restore" if maximized else "maximize")
        self.retint()

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition().toPoint() - self.window_.frameGeometry().topLeft()
            handle = self.window_.windowHandle()
            if handle is not None and handle.startSystemMove():
                self._press = None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._press is not None and e.buttons() & Qt.MouseButton.LeftButton and not self.window_.isMaximized():
            self.window_.move(e.globalPosition().toPoint() - self._press)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._press = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.window_.toggle_maximized()


class FramelessWindow(QMainWindow):
    """A QMainWindow without the native frame. `content` holds the real UI; `close_requested()` is what the X does (the shell hides to the tray)."""

    def __init__(self, title: str = "Nebula", logo: str = "", parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(720, 480)
        self.setMouseTracking(True)
        # rounded corners: Windows 11 asks the DWM (showEvent); everywhere else the window is translucent and paints its own rounding + shadow
        self.dwm_rounding = windows_build() >= 22000
        self.rounded = not self.dwm_rounding
        if self.rounded:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.shadow = ShadowFrame(self, theme)
        self.setCentralWidget(self.shadow)
        sl = QVBoxLayout(self.shadow)
        sl.setSpacing(0)
        self.root = RootWidget(self.shadow, theme)
        sl.addWidget(self.root)
        self._apply_margins()
        lay = QVBoxLayout(self.root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.titlebar = TitleBar(self, title, logo, theme)
        lay.addWidget(self.titlebar)
        self.content = QWidget(self.root)
        self.content.setMouseTracking(True)
        lay.addWidget(self.content, 1)
        self._resize_edges: Qt.Edge | None = None
        self._resize_start: tuple[QPoint, QRect] | None = None
        self.hide_on_close = True
        self.restore_maximized = False  # host 1.3.4: the window was maximised before it was hidden / minimised - showing it again keeps that

    def _apply_margins(self) -> None:
        m = SHADOW if self.rounded and not (self.isMaximized() or self.isFullScreen()) else 0
        self.shadow.layout().setContentsMargins(m, m - 2 if m else 0, m, m + 2 if m else 0)
        self.shadow.update()
        self.root.update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._apply_dwm()

    def _apply_dwm(self) -> None:
        if self.dwm_rounding:
            dwm_round_corners(self, rounded=not (self.isMaximized() or self.isFullScreen()))

    # -- window buttons
    def toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
            self.titlebar.set_maximized(False)
        else:
            self.showMaximized()
            self.titlebar.set_maximized(True)

    def close_requested(self) -> None:
        """The X: hide (the tray keeps the program alive) or close for real when `hide_on_close` is False."""
        if self.hide_on_close:
            self.hide()
        else:
            self.close()

    # -- resizing by the edges
    def edges_at(self, pos: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if self.isMaximized():
            return edges
        if pos.x() <= EDGE:
            edges |= Qt.Edge.LeftEdge
        if pos.x() >= self.width() - EDGE:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= EDGE:
            edges |= Qt.Edge.TopEdge
        if pos.y() >= self.height() - EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _cursor_for(self, edges: Qt.Edge) -> Qt.CursorShape:
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            tl = bool(edges & Qt.Edge.LeftEdge) == bool(edges & Qt.Edge.TopEdge)
            return Qt.CursorShape.SizeFDiagCursor if tl else Qt.CursorShape.SizeBDiagCursor
        if horizontal:
            return Qt.CursorShape.SizeHorCursor
        if vertical:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, e: QMouseEvent) -> None:
        edges = self.edges_at(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and edges:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemResize(edges):
                return
            self._resize_edges = edges
            self._resize_start = (e.globalPosition().toPoint(), self.geometry())
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._resize_edges is not None and self._resize_start is not None:
            self._manual_resize(e.globalPosition().toPoint())
            return
        self.setCursor(self._cursor_for(self.edges_at(e.position().toPoint())))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._resize_edges = None
        self._resize_start = None
        super().mouseReleaseEvent(e)

    def _manual_resize(self, now: QPoint) -> None:
        assert self._resize_start is not None and self._resize_edges is not None
        start, geo = self._resize_start
        rect = QRect(geo)
        dx, dy = now.x() - start.x(), now.y() - start.y()
        edges = self._resize_edges
        if edges & Qt.Edge.LeftEdge:
            rect.setLeft(min(rect.left() + dx, rect.right() - self.minimumWidth()))
        if edges & Qt.Edge.RightEdge:
            rect.setRight(max(rect.right() + dx, rect.left() + self.minimumWidth()))
        if edges & Qt.Edge.TopEdge:
            rect.setTop(min(rect.top() + dy, rect.bottom() - self.minimumHeight()))
        if edges & Qt.Edge.BottomEdge:
            rect.setBottom(max(rect.bottom() + dy, rect.top() + self.minimumHeight()))
        self.setGeometry(rect)

    def changeEvent(self, e: QEvent) -> None:
        if e.type() == QEvent.Type.WindowStateChange:
            self.titlebar.set_maximized(self.isMaximized())
            self._apply_margins()
            if not self.isMinimized():
                self.restore_maximized = self.isMaximized()
            self._apply_dwm()
        super().changeEvent(e)


__all__ = [
    "EDGE", "SHADOW", "WALLPAPER_MAX", "FramelessWindow", "GlassFrame", "RootWidget", "ShadowFrame", "TitleBar", "blurred_pixmap", "dwm_round_corners",
    "paint_glass", "root_of", "rounded_path", "windows_build",
]

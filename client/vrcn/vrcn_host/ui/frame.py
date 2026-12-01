"""vrcn_host.ui.frame - the frameless window chrome: own title bar (logo, title, minimise / maximise / close as flat tinted icons, close hover in
`danger`), dragging by the title bar, resizing by the edges (8 px margin) through the window system (`QWindow.startSystemMove / startSystemResize`,
Qt 6), a fallback that moves the window by hand.

`FramelessWindow.content` is the widget below the title bar; subclasses put their layout there. `FramelessWindow.root` (`QWidget#root`) paints the
theme's wallpaper (`bg_image` + `bg_image_opacity` / `bg_image_blur` / `bg_image_fit` fill | fit | tile) under everything: `set_wallpaper(tokens)`.
The blur is a one-off QGraphicsBlurEffect render of the source image (cached per path + radius, source scaled to <= 1600 px first), so a blurred
wallpaper costs one render at load, not one per paint. On Windows the native frame is gone (Qt.FramelessWindowHint); the taskbar button and Alt+Tab
stay. The real look (DPI, snapping) can only be judged on Windows - offscreen tests only build and show it."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from vrcn_host.theme import Theme

log = logging.getLogger("vrcn.frame")
EDGE = 8
WALLPAPER_MAX = 1600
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
    """`QWidget#root`: the stylesheet paints bg2, then the wallpaper (if any) with opacity on top; everything else sits above it."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("root")
        self.setMouseTracking(True)
        self.wallpaper: QPixmap | None = None
        self.opacity = 1.0
        self.fit = "fill"

    def set_wallpaper(self, tokens: dict) -> None:
        """From the resolved theme tokens: bg_image (path), bg_image_opacity (0..1), bg_image_blur (px), bg_image_fit."""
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
        self.wallpaper = blurred_pixmap(path, blur) if path and Path(path).is_file() else None
        if self.wallpaper is not None and self.wallpaper.isNull():
            self.wallpaper = None
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        pix = self.wallpaper
        if pix is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(self.opacity)
        r = self.rect()
        if self.fit == "tile":
            p.drawTiledPixmap(r, pix)
        elif self.fit == "fit":
            scaled = pix.scaled(r.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((r.width() - scaled.width()) // 2, (r.height() - scaled.height()) // 2, scaled)
        else:  # fill: cover, centred crop
            scaled = pix.scaled(r.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((r.width() - scaled.width()) // 2, (r.height() - scaled.height()) // 2, scaled)
        p.end()


class TitleBar(QFrame):
    """Logo + title on the left, three flat window buttons on the right. A double click toggles maximise; a press starts a system move."""

    def __init__(self, window: FramelessWindow, title: str, logo: str = "", theme: Theme | None = None):
        super().__init__(window)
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

    def __init__(self, title: str = "VRCN", logo: str = "", parent: QWidget | None = None, theme: Theme | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(720, 480)
        self.setMouseTracking(True)
        self.root = RootWidget(self)
        self.setCentralWidget(self.root)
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
        super().changeEvent(e)


__all__ = ["EDGE", "WALLPAPER_MAX", "FramelessWindow", "RootWidget", "TitleBar", "blurred_pixmap"]

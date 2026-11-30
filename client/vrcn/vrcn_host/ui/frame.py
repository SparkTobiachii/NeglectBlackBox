"""vrcn_host.ui.frame - the frameless window chrome: own title bar (logo, title, minimise / maximise / close), dragging by the title bar, resizing by
the edges (8 px margin) through the window system (`QWindow.startSystemMove / startSystemResize`, Qt 6), a fallback that moves the window by hand.

`FramelessWindow.content` is the widget below the title bar; subclasses put their layout there. On Windows the native frame is gone (Qt.FramelessWindowHint);
the taskbar button and Alt+Tab stay. The real look (DPI, snapping) can only be judged on Windows - offscreen tests only build and show it."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

EDGE = 8


class TitleBar(QFrame):
    """Logo + title on the left, three window buttons on the right. A double click toggles maximise; a press starts a system move."""

    def __init__(self, window: FramelessWindow, title: str, logo: str = ""):
        super().__init__(window)
        self.window_ = window
        self.setObjectName("titlebar")
        self.setFixedHeight(38)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 0, 0)
        lay.setSpacing(8)
        self.logo = QLabel(self)
        if logo:
            pix = QPixmap(logo)
            if not pix.isNull():
                self.logo.setPixmap(pix.scaledToHeight(20, Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(self.logo)
        self.title = QLabel(title, self)
        self.title.setObjectName("title")
        lay.addWidget(self.title)
        lay.addStretch(1)
        self.extra = QHBoxLayout()
        self.extra.setSpacing(6)
        lay.addLayout(self.extra)
        self.btn_min = self._button("─", "min", window.showMinimized)
        self.btn_max = self._button("□", "max", window.toggle_maximized)
        self.btn_close = self._button("✕", "close", window.close_requested)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(b)
        self._press: QPoint | None = None

    def _button(self, text: str, tone: str, slot) -> QPushButton:
        b = QPushButton(text, self)
        b.setObjectName("winbtn")
        b.setProperty("tone", tone)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _=False: slot())
        return b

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

    def __init__(self, title: str = "VRCN", logo: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(720, 480)
        self.setMouseTracking(True)
        root = QWidget(self)
        root.setObjectName("root")
        root.setMouseTracking(True)
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.titlebar = TitleBar(self, title, logo)
        lay.addWidget(self.titlebar)
        self.content = QWidget(root)
        self.content.setMouseTracking(True)
        lay.addWidget(self.content, 1)
        self._resize_edges: Qt.Edge | None = None
        self._resize_start: tuple[QPoint, QRect] | None = None
        self.hide_on_close = True

    # -- window buttons
    def toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
            self.titlebar.btn_max.setText("□")
        else:
            self.showMaximized()
            self.titlebar.btn_max.setText("❐")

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
            self.titlebar.btn_max.setText("❐" if self.isMaximized() else "□")
        super().changeEvent(e)


__all__ = ["EDGE", "FramelessWindow", "TitleBar"]

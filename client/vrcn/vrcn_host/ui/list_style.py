"""vrcn_host.ui.list_style - one look for every list and table of the program (host 1.3.1, REDESIGN_PLAN step 3, owner: "the lists look dead, the
rows are hard to read and need more feedback on hover").

Central, like the wheel guard: an application event filter (`install(app)`, `main.run`) polishes every QTableView / QTreeView / QListView (list mode)
when Qt polishes it - no page has to do anything:

- whole-row feedback: the row under the mouse gets a soft glass band with a thin accent edge, selected rows an `accent_soft` band with an `accent`
  edge, both rounded (`ROW_RADIUS`); thin separators in `glass_line` between the rows. The bands are painted UNDER the items (viewport paint, then
  Qt paints the cells on top), so per-column delegates (pills, icons) keep working and get the band too;
- taller rows (the theme's `row_height` + ROW_EXTRA) and, via base.qss `[vrcnRows="true"]`, tables / trees sit in a rounded glass card with inner
  padding (text no longer at the very edge), the cells' own hover / selection fill is switched off.

Left alone: views with their own whole-view delegate (cards, feeds: the delegate's class is not QStyledItemDelegate), icon-mode lists, combo box /
completer popups, the settings category list, and any view with the property `vrcnPlain` = True. `RowPolisher.row_bands(view)` answers which
bands a paint would draw (tests). Colours are theme tokens read at paint time."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPersistentModelIndex, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QListView, QTableView, QTreeView, QWidget

from vrcn_host.theme import Theme

ROW_EXTRA = 8  # px on top of the theme's row height (tables)
ROW_RADIUS = 8.0
PROP = "vrcnRows"
SKIP_NAMES = {"settingsnav"}
_POLISH = QEvent.Type.Polish
_PAINT = QEvent.Type.Paint
_MOVE = QEvent.Type.MouseMove
_LEAVE = QEvent.Type.Leave


def _plain_delegate(view: QAbstractItemView) -> bool:
    d = view.itemDelegate()
    return d is None or d.metaObject().className() in ("QStyledItemDelegate", "QItemDelegate")


def wanted(view: object) -> bool:
    """Does this item view get the row look?"""
    if not isinstance(view, (QTableView, QTreeView, QListView)):
        return False
    if view.property("vrcnPlain") or view.objectName() in SKIP_NAMES:
        return False
    if isinstance(view, QListView) and view.viewMode() == QListView.ViewMode.IconMode:
        return False
    w: QWidget | None = view
    while w is not None:  # a combo box's popup list or a completer popup
        if isinstance(w, QComboBox) or w.inherits("QComboBoxPrivateContainer"):
            return False
        if w.isWindow():
            break
        w = w.parentWidget()
    win = view.window()
    if win is not None and win is not view and win.inherits("QComboBoxPrivateContainer"):
        return False
    return _plain_delegate(view)


class RowPolisher(QObject):
    """The application filter (Polish) + the viewport filter of every polished view (hover tracking, the bands under the items)."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.views: dict[int, QAbstractItemView] = {}  # id(viewport) -> view
        self.hover: dict[int, QPersistentModelIndex] = {}  # id(view) -> column-0 index of the row under the mouse

    # -- polish
    def polish(self, view: QAbstractItemView) -> bool:
        if not wanted(view):
            return False
        vp = view.viewport()
        if vp is None or id(vp) in self.views:
            return id(vp) in self.views if vp is not None else False
        self.views[id(vp)] = view
        vid, vpid = id(view), id(vp)
        view.destroyed.connect(lambda *_a, a=vid, b=vpid: (self.views.pop(b, None), self.hover.pop(a, None)))
        view.setMouseTracking(True)
        vp.setMouseTracking(True)
        vp.installEventFilter(self)
        view.setProperty(PROP, True)
        if isinstance(view, QTableView):
            view.setShowGrid(False)
            view.setWordWrap(False)  # one line per row, long text ends in "…" (wrapped cells made the rows uneven)
            view.setTextElideMode(Qt.TextElideMode.ElideRight)
            vh = view.verticalHeader()
            want = Theme.current().metric("row_height", 30) + ROW_EXTRA
            if vh.defaultSectionSize() < want:
                vh.setDefaultSectionSize(want)
        return True

    # -- geometry
    @staticmethod
    def row_rect(view: QAbstractItemView, index) -> QRect:
        r = view.visualRect(index)
        return QRect(0, r.top(), view.viewport().width(), r.height())

    @staticmethod
    def _row_index(view: QAbstractItemView, y: int):
        vp = view.viewport()
        for x in (vp.width() // 2, 4, vp.width() - 4):
            idx = view.indexAt(QPoint(x, y))
            if idx.isValid():
                return idx.siblingAtColumn(0)
        return None

    def visible_rows(self, view: QAbstractItemView) -> list:
        out, y, h = [], 0, view.viewport().height()
        guard = 0
        while y < h and guard < 400:
            guard += 1
            idx = None
            for dy in range(0, 12, 2):  # rows with a margin leave small gaps between them
                idx = self._row_index(view, y + dy)
                if idx is not None:
                    break
            if idx is None:
                break
            r = self.row_rect(view, idx)
            out.append(idx)
            y = max(y + 1, r.bottom() + 1)
        return out

    def row_bands(self, view: QAbstractItemView) -> list[tuple[str, QRect]]:
        """("selected" | "hover" | "line", rect) the next paint draws."""
        bands: list[tuple[str, QRect]] = []
        sel = view.selectionModel()
        hover = self.hover.get(id(view))
        hover_ok = hover is not None and hover.isValid()
        rows = self.visible_rows(view)
        for i, idx in enumerate(rows):
            r = self.row_rect(view, idx)
            selected = sel is not None and sel.isRowSelected(idx.row(), idx.parent())
            hovered = hover_ok and idx.row() == hover.row() and idx.parent() == hover.parent()  # type: ignore[union-attr]
            if selected:
                bands.append(("selected", r))
            elif hovered:
                bands.append(("hover", r))
            elif i + 1 < len(rows):
                bands.append(("line", r))
        return bands

    # -- events
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        t = event.type()
        if t == _POLISH:
            if isinstance(obj, QAbstractItemView):
                self.polish(obj)
            return False
        if t not in (_PAINT, _MOVE, _LEAVE):
            return False
        view = self.views.get(id(obj))
        if view is None:
            return False
        if t == _PAINT:
            self.paint(view, obj)  # type: ignore[arg-type]
        elif t == _MOVE:
            idx = self._row_index(view, int(event.position().y()))  # type: ignore[attr-defined]
            old = self.hover.get(id(view))
            new = QPersistentModelIndex(idx) if idx is not None else None
            if (old is None) != (new is None) or (old is not None and new is not None and old != new):
                if new is None:
                    self.hover.pop(id(view), None)
                else:
                    self.hover[id(view)] = new
                view.viewport().update()
        elif t == _LEAVE and self.hover.pop(id(view), None) is not None:
            view.viewport().update()
        return False

    def paint(self, view: QAbstractItemView, vp: QWidget) -> None:
        bands = self.row_bands(view)
        if not bands:
            return
        theme = Theme.current()
        p = QPainter(vp)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            line = theme.qcolor("glass_line")
            for kind, r in bands:
                if kind == "line":
                    p.setPen(QPen(line, 1))
                    y = r.bottom() + 0.5
                    p.drawLine(QRectF(r).left() + 10, y, QRectF(r).right() - 10, y)
                    continue
                rect = QRectF(r).adjusted(2.5, 1.5, -2.5, -1.5)
                path = QPainterPath()
                path.addRoundedRect(rect, ROW_RADIUS, ROW_RADIUS)
                if kind == "selected":
                    fill, edge = theme.qcolor("accent_soft"), theme.qcolor("accent")
                    edge.setAlphaF(0.85)
                else:
                    fill, edge = theme.qcolor("glass_hover"), theme.qcolor("accent")
                    edge.setAlphaF(0.45)
                p.fillPath(path, fill)
                p.setPen(QPen(edge, 1))
                p.drawPath(path)
        finally:
            p.end()


_POLISHER: RowPolisher | None = None


def install(app: QApplication | None = None) -> RowPolisher | None:
    """Install the polisher once on the application (idempotent); views polished before stay as they are."""
    global _POLISHER
    app = app or QApplication.instance()  # type: ignore[assignment]
    if app is None:
        return None
    if _POLISHER is None:
        _POLISHER = RowPolisher(app)
        app.installEventFilter(_POLISHER)
    return _POLISHER


__all__ = ["PROP", "ROW_EXTRA", "ROW_RADIUS", "RowPolisher", "install", "wanted"]

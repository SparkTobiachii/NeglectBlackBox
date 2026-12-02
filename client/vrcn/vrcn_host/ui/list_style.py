"""vrcn_host.ui.list_style - one look for every list and table of the program (host 1.3.1, REDESIGN_PLAN step 3, owner: "the lists look dead, the
rows are hard to read and need more feedback on hover").

Central, like the wheel guard: an application event filter (`install(app)`, `main.run`) polishes every QTableView / QTreeView / QListView (list mode)
when Qt polishes it - no page has to do anything:

- every row is a TILE (package / host 1.3.1 round 2, owner: "more modern, space between the items, own tiles, a small zoom on hover"): a rounded
  glass tile with a `glass_line` edge and TILE_GAP px of space to its neighbours; the hovered tile grows by HOVER_GROW px (animated, HOVER_MS,
  follows the theme's animation speed) with a soft shadow and an accent edge; selected tiles are `accent_soft` with an `accent` edge. The tiles
  are painted UNDER the items (viewport paint, then Qt paints the cells on top), so per-column delegates (pills, icons) keep working;
- taller rows (the theme's `row_height` + ROW_EXTRA); via base.qss `[vrcnRows="true"]` the view itself is transparent (the tiles carry the look),
  the cells get inner padding and their own hover / selection fill is switched off.

Left alone: views with their own whole-view delegate (cards, feeds: the delegate's class is not QStyledItemDelegate), icon-mode lists, combo box /
completer popups, the settings category list, and any view with the property `vrcnPlain` = True. `RowPolisher.row_bands(view)` answers which
bands a paint would draw (tests). Colours are theme tokens read at paint time."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QListView, QTableView, QTreeView, QWidget

from vrcn_host.theme import Theme

ROW_EXTRA = 16  # px on top of the theme's row height (tables): room for the tile + the gap
ROW_RADIUS = 10.0
TILE_GAP = 3  # px above / below every tile (6 px between two rows)
TILE_INSET = 4  # px left / right of every tile
HOVER_GROW = 3  # px the hovered tile grows to every side (the "zoom")
HOVER_MS = 140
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
        self.grow: dict[int, float] = {}  # id(view) -> 0..1 progress of the hovered tile's zoom
        self._anims: dict[int, Any] = {}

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
        if isinstance(view, QTreeView):
            view.header().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if isinstance(view, QTableView):
            view.setShowGrid(False)
            view.setWordWrap(False)  # one line per row, long text ends in "…" (wrapped cells made the rows uneven)
            view.setTextElideMode(Qt.TextElideMode.ElideRight)
            view.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)  # over the left-aligned cells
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
        """("tile" | "selected" | "hover", rect) - one tile per visible row - the next paint draws."""
        bands: list[tuple[str, QRect]] = []
        sel = view.selectionModel()
        hover = self.hover.get(id(view))
        hover_ok = hover is not None and hover.isValid()
        rows = self.visible_rows(view)
        for idx in rows:
            r = self.row_rect(view, idx)
            selected = sel is not None and sel.isRowSelected(idx.row(), idx.parent())
            hovered = hover_ok and idx.row() == hover.row() and idx.parent() == hover.parent()  # type: ignore[union-attr]
            bands.append(("selected" if selected else "hover" if hovered else "tile", r))  # package 1.3.1 round 2: every row is a tile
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
                    self._animate(view)
                view.viewport().update()
        elif t == _LEAVE and self.hover.pop(id(view), None) is not None:
            view.viewport().update()
        return False

    def _animate(self, view: QAbstractItemView) -> None:
        """The hovered tile grows by HOVER_GROW px over HOVER_MS (the theme's animation speed; off = at once)."""
        vid = id(view)
        ms = Theme.current().anim_ms(HOVER_MS) if hasattr(Theme.current(), "anim_ms") else HOVER_MS
        if ms <= 0:
            self.grow[vid] = 1.0
            return
        anim = self._anims.get(vid)
        if anim is None:
            anim = QVariantAnimation(self)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            vp = view.viewport()

            def step(v, d=vid, w=vp) -> None:
                self.grow[d] = float(v)
                w.update()

            anim.valueChanged.connect(step)
            self._anims[vid] = anim
        anim.stop()
        anim.setDuration(int(ms))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        self.grow[vid] = 0.0
        anim.start()

    def paint(self, view: QAbstractItemView, vp: QWidget) -> None:
        bands = self.row_bands(view)
        if not bands:
            return
        theme = Theme.current()
        p = QPainter(vp)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            tile, edge_line = theme.qcolor("glass_hover"), theme.qcolor("glass_line")
            grow = self.grow.get(id(view), 1.0)
            for kind, r in bands:
                rect = QRectF(r).adjusted(TILE_INSET + 0.5, TILE_GAP + 0.5, -TILE_INSET - 0.5, -TILE_GAP - 0.5)
                if kind == "hover":
                    g = HOVER_GROW * grow
                    rect = rect.adjusted(-g, -g * 0.6, g, g * 0.6)  # the "zoom": the tile grows towards its neighbours
                    shadow = theme.qcolor("shadow", 0.18 * grow) if "shadow" in theme.tokens else theme.qcolor("bg0", 0.3 * grow)
                    for k in (3, 2, 1):
                        sp = QPainterPath()
                        sp.addRoundedRect(rect.adjusted(-k, -k + 2, k, k + 2), ROW_RADIUS + k, ROW_RADIUS + k)
                        p.fillPath(sp, shadow)
                path = QPainterPath()
                path.addRoundedRect(rect, ROW_RADIUS, ROW_RADIUS)
                if kind == "selected":
                    fill, edge = theme.qcolor("accent_soft"), theme.qcolor("accent")
                    edge.setAlphaF(0.9)
                elif kind == "hover":
                    fill, edge = theme.qcolor("glass_hover"), theme.qcolor("accent")
                    fill.setAlphaF(min(1.0, fill.alphaF() * (1.6 + grow)))
                    edge.setAlphaF(0.25 + 0.4 * grow)
                else:
                    fill, edge = tile, edge_line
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

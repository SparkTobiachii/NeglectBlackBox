"""vrcn_host.ui.sidebar_editor - the sidebar editor (host 1.2.0): a tree of groups with their pages. Drag & drop moves and sorts pages (and groups),
"New group" / "Rename" (or double click) / "Delete group" (its pages go to "Other", nothing is lost) / "Reset to default". Every change is saved at
once to the settings key `nav.layout` and announced with `changed(layout)`; the shell rebuilds the rail live.

Used twice: `SidebarDialog` (right click on the sidebar -> "Edit sidebar…") and `SidebarPage` (Settings > Sidebar, with the hover timing
`nav.hover_delay`). The rules (unknown keys, hidden pages keep their place) live in `vrcn_host.ui.nav_layout`."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from vrcn_host.theme import Theme
from vrcn_host.ui import nav_layout as nl
from vrcn_host.ui.widgets import button, label

log = logging.getLogger("vrcn.sidebar_editor")
KIND = Qt.ItemDataRole.UserRole + 1  # "group" | "page"
KEY = Qt.ItemDataRole.UserRole + 2
HOVER_LABELS = (("fast", "Fast (opens after ~0.1 s)"), ("calm", "Calm (opens after ~0.3 s)"))
MODE_LABELS = (("expanded", "Expanded - always open, profile on top"), ("compact", "Compact - always open, narrow"), ("icon", "Icon only - opens on hover"))


class _Tree(QTreeWidget):
    """A QTreeWidget that tidies up after every drop: pages always inside a group, groups always on top."""

    dropped = Signal()

    def dropEvent(self, e) -> None:
        super().dropEvent(e)
        self.normalize()
        self.dropped.emit()

    def normalize(self) -> None:
        last_group: QTreeWidgetItem | None = None
        i = 0
        while i < self.topLevelItemCount():
            item = self.topLevelItem(i)
            if item is None:
                break
            if item.data(0, KIND) == "page":  # a page dropped between the groups: into the group above (or the first group)
                self.takeTopLevelItem(i)
                target = last_group or (self.topLevelItem(0) if self.topLevelItemCount() else None)
                if target is None:
                    target = _group_item(nl.OTHER)
                    self.addTopLevelItem(target)
                target.addChild(item)
                continue
            last_group = item
            j = 0
            while j < item.childCount():  # a group dropped into a group: back to the top level, right after its host
                child = item.child(j)
                if child.data(0, KIND) == "group":
                    item.takeChild(j)
                    self.insertTopLevelItem(self.indexOfTopLevelItem(item) + 1, child)
                    continue
                j += 1
            item.setExpanded(True)
            i += 1


def _group_item(name: str) -> QTreeWidgetItem:
    it = QTreeWidgetItem([name])
    it.setData(0, KIND, "group")
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled)
    f = it.font(0)
    f.setBold(True)
    it.setFont(0, f)
    return it


class SidebarEditor(QWidget):
    changed = Signal(list)

    def __init__(self, ctx: Any, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("sidebarEditor")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        hint = label("Drag pages between groups and into order. Double click a group to rename it. Deleting a group moves its pages to \"Other\".", "muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tree = _Tree(self)
        self.tree.setObjectName("sidebarTree")
        self.tree.setHeaderHidden(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setIndentation(18)
        self.tree.dropped.connect(self.save)
        self.tree.itemChanged.connect(self._item_changed)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_new = button("New group", "secondary", self.new_group, icon="plus")
        self.btn_rename = button("Rename", "secondary", self.rename_selected, icon="edit")
        self.btn_delete = button("Delete group", "danger-soft", self.delete_selected, icon="trash")
        self.btn_reset = button("Reset to default", "ghost", self.reset, icon="refresh")
        for b in (self.btn_new, self.btn_rename, self.btn_delete):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_reset)
        lay.addLayout(row)
        self._loading = False
        self.load()

    # -- model
    def entries(self) -> list:
        try:
            return list(self.ctx.visible_nav())
        except Exception:
            log.debug("visible_nav failed", exc_info=True)
            return []

    def load(self) -> None:
        self._loading = True
        self.tree.clear()
        entries = {e.key: e for e in self.entries()}
        theme = self.ctx.theme if isinstance(self.ctx.theme, Theme) else Theme.current()
        for name, keys in nl.resolve([(e.key, e.group) for e in entries.values()], self.ctx.settings.get("nav.layout")):
            g = _group_item(name)
            self.tree.addTopLevelItem(g)
            for key in keys:
                e = entries[key]
                it = QTreeWidgetItem([e.label])
                it.setData(0, KIND, "page")
                it.setData(0, KEY, key)
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled)
                if e.icon:
                    it.setIcon(0, theme.qicon(e.icon, "text2"))
                g.addChild(it)
            g.setExpanded(True)
        self._loading = False

    def groups(self) -> list[tuple[str, list[str]]]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(i)
            if g is None:
                continue
            out.append((g.text(0), [str(g.child(j).data(0, KEY)) for j in range(g.childCount())]))
        return out

    def layout_now(self) -> list[dict]:
        return nl.to_layout(self.groups(), self.ctx.settings.get("nav.layout"), {e.key for e in self.entries()})

    def save(self) -> None:
        if self._loading:
            return
        layout = self.layout_now()
        self.ctx.settings.set("nav.layout", layout)
        self.changed.emit(layout)

    def apply(self, layout: list[dict] | None) -> None:
        self.ctx.settings.set("nav.layout", layout)
        self.load()
        self.changed.emit(layout or [])

    # -- actions
    def _selected_group(self) -> QTreeWidgetItem | None:
        it = self.tree.currentItem()
        if it is None:
            return None
        return it if it.data(0, KIND) == "group" else it.parent()

    def new_group(self, name: str = "") -> str:
        if not name:
            text, ok = QInputDialog.getText(self, "New group", "Name of the group:")
            if not ok or not text.strip():
                return ""
            name = text.strip()
        layout = nl.create_group(self.layout_now(), name)
        self.apply(layout)
        return layout[-1]["name"]

    def rename_selected(self, new: str = "") -> None:
        g = self._selected_group()
        if g is None:
            return
        if not new:
            text, ok = QInputDialog.getText(self, "Rename group", "New name:", text=g.text(0))
            if not ok:
                return
            new = text
        self.apply(nl.rename_group(self.layout_now(), g.text(0), new))

    def delete_selected(self) -> None:
        g = self._selected_group()
        if g is not None:
            self.apply(nl.delete_group(self.layout_now(), g.text(0)))

    def reset(self) -> None:
        self.ctx.settings.set("nav.collapsed", [])
        self.apply(None)

    def _item_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._loading or item.data(0, KIND) != "group":
            return
        names = [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount()) if self.tree.topLevelItem(i) is not item]  # type: ignore[union-attr]
        text = item.text(0).strip()[:40] or nl.OTHER
        unique = nl.unique_name([{"name": n} for n in names], text)
        if unique != item.text(0):
            self._loading = True
            item.setText(0, unique)
            self._loading = False
        self.save()


class SidebarPage(QWidget):
    """Settings > Sidebar: the mode (expanded / compact / icon only, `nav.mode`), the hover timing + the editor."""

    def __init__(self, ctx: Any, on_change: Callable[[list], None] | None = None, on_mode: Callable[[str], None] | None = None):
        super().__init__()
        self.ctx = ctx
        self.on_mode = on_mode
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label("Sidebar", "h2"))
        form = QFormLayout()
        self.mode = QComboBox()
        for key, text in MODE_LABELS:
            self.mode.addItem(text, key)
        self.mode.setCurrentIndex(max(0, self.mode.findData(str(ctx.settings.get("nav.mode", "expanded") or "expanded"))))
        self.mode.currentIndexChanged.connect(lambda _i: self._mode_changed())
        form.addRow("Sidebar", self.mode)
        self.hover = QComboBox()
        for key, text in HOVER_LABELS:
            self.hover.addItem(text, key)
        cur = str(ctx.settings.get("nav.hover_delay", "fast") or "fast")
        self.hover.setCurrentIndex(max(0, self.hover.findData(cur)))
        self.hover.currentIndexChanged.connect(lambda _i: ctx.settings.set("nav.hover_delay", str(self.hover.currentData())))
        form.addRow("Open on hover (icon only)", self.hover)
        lay.addLayout(form)
        self.editor = SidebarEditor(ctx, self)
        if on_change is not None:
            self.editor.changed.connect(on_change)
        lay.addWidget(self.editor, 1)


    def _mode_changed(self) -> None:
        mode = str(self.mode.currentData())
        self.ctx.settings.set("nav.mode", mode)
        if self.on_mode is not None:
            self.on_mode(mode)


class SidebarDialog(QDialog):
    def __init__(self, ctx: Any, parent: QWidget | None = None, on_change: Callable[[list], None] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Edit sidebar")
        self.setObjectName("sidebarDialog")
        self.resize(460, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.addWidget(label("Edit sidebar", "h2"))
        self.editor = SidebarEditor(ctx, self)
        if on_change is not None:
            self.editor.changed.connect(on_change)
        lay.addWidget(self.editor, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Done", "primary", self.accept))
        lay.addLayout(row)

    def done(self, result: int) -> None:
        try:
            self.editor.ctx.settings.save()
        except Exception:
            log.debug("settings not saved", exc_info=True)
        super().done(result)


__all__ = ["HOVER_LABELS", "MODE_LABELS", "SidebarDialog", "SidebarEditor", "SidebarPage"]
